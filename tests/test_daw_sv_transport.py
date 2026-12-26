"""Session View transport parity tests (sv-transport):
- Stop All Clips is quantized and keeps the transport rolling
- Back to Arrangement lights up only when Session output differs and resumes Arrangement without stopping transport
- Launching a clip or scene while stopped starts the transport cleanly
- Double Stop returns cleanly to 1.1.1 (serialized after transport_stop)
- Recording Session clips/scenes into the Arrangement with #btnRec (including past song end)
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False, timeout=_timeouts.scaled(120),
    )
    if res.returncode != 0:
        raise AssertionError(
            f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return json.loads(res.stdout)


HARNESS = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

class ClassList {
  constructor() { this._s = new Set(); }
  add(...cs) { cs.filter(Boolean).forEach((c) => this._s.add(c)); }
  remove(...cs) { cs.forEach((c) => this._s.delete(c)); }
  toggle(c, f) { const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; }
  contains(c) { return this._s.has(c); }
}
class El {
  constructor(tag, id) {
    this.tagName = String(tag || 'div').toUpperCase();
    this.attributes = {};
    this.dataset = {};
    this.style = {};
    this.classList = new ClassList();
    this.listeners = {};
    this._text = '';
    this.hidden = false;
    this.disabled = false;
    if (id) { this._id = id; this.attributes.id = id; }
  }
  get id() { return this._id || ''; }
  set id(v) { this._id = v; this.attributes.id = v; }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v == null ? '' : v); }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return this.attributes[k] !== undefined ? this.attributes[k] : null; }
  addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); }
  click() { if (typeof this.onclick === 'function') this.onclick({}); (this.listeners.click || []).forEach((fn) => fn({})); }
}

const els = {
  '#btnBackToArr': new El('button', 'btnBackToArr'),
  '#btnPlay': new El('button', 'btnPlay'),
  '#btnStop': new El('button', 'btnStop'),
  '#btnRec': new El('button', 'btnRec'),
};
const evs = {};
const calls = [];
const logs = [];
const toasts = [];
let nowMs = 1000;

const HX = {
  $: (s) => els[s] || null,
  $$: (s) => (els[s] ? [els[s]] : []),
  on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
  emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  log: (k, m) => logs.push([k, m]),
  toast: (m) => toasts.push(m),
  info: () => {},
  exportBusy: () => false,
  exportRefused: () => false,
  liveEngine: {
    kick: () => {},
    rec: async (on) => { calls.push(['transport_set_record_enable', { enabled: on }]); },
    loop: async (on, rangeOnly) => { calls.push(['live_loop', { on: !!on, rangeOnly: !!rangeOnly }]); return {}; },
  },
  mcp: {
    connected: true,
    tools: ['cue_list', 'cue_launch', 'scene_launch', 'cue_stop', 'cue_set_clip', 'cue_capture_to_arrangement', 'region_resize_samples', 'region_resize_bbt', 'track_get_regions', 'session_undo', 'session_redo', 'transport_play', 'transport_stop', 'transport_locate_sample'],
    has: (n) => HX.mcp.tools.includes(n),
    call: async (name, args) => {
      calls.push([name, args || {}]);
      if (typeof ctx._onMcp === 'function') return ctx._onMcp(name, args || {});
      return {};
    },
    play: async () => { calls.push(['transport_play', {}]); return {}; },
    stop: async () => { calls.push(['transport_stop', {}]); return {}; },
    locate: async (sample) => { calls.push(['transport_locate_sample', { sample }]); return {}; },
    loopToggle: async (enabled) => { calls.push(['transport_loop_toggle', { enabled }]); return {}; },
    loopRange: async (a, b) => { calls.push(['transport_loop_location_samples', { a, b }]); return {}; },
  },
};

const localStore = new Map();
const localStorage = {
  getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
  setItem: (k, v) => localStore.set(k, String(v)),
  removeItem: (k) => localStore.delete(k),
};
const ctx = {
  window: null,
  HX,
  els,
  calls,
  logs,
  toasts,
  localStorage,
  performance: { now: () => nowMs },
  setNow: (v) => { nowMs = v; },
  requestAnimationFrame: () => 1,
  setTimeout: (fn) => { return 1; },
  clearTimeout: () => {},
  setInterval: () => 1,
  clearInterval: () => {},
  console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
};
ctx.window = ctx;
vm.createContext(ctx);

function loadJs(rel) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
}
loadJs('js/store.js');
HX.S.session = {
  name: 'Demo', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [
    { id: 't1', name: 'Drums', kind: 'midi', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } },
    { id: 't2', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } },
  ],
  returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
};
HX.S.scenes = [
  { name: 'Scene 1', len: 8, slots: [{ name: 'Drums 1', clipId: 'c1', len: 8 }, { name: 'Gtr 1', clipId: 'c2', len: 8 }] },
  { name: 'Scene 2', len: 8, slots: [{ name: 'Drums 2', clipId: 'c3', len: 8 }, { name: 'Gtr 2', clipId: 'c4', len: 8 }] },
];
loadJs('js/transport.js');
loadJs('js/cues.js');
"""


class TestSessionTransport(unittest.TestCase):
    def test_stop_all_clips_is_quantized_and_keeps_transport_rolling(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  HX.T.playing = true; HX.T.anchorBeat = 8; HX.T.anchorT = 1000;
  HX.cues.rolling = true;
  HX.cues.tracks = {
    t1: { playingSlot: 0, slots: { 0: { slot: 0, state: 'running', name: 'Drums 1' } } },
    t2: { playingSlot: 0, slots: { 0: { slot: 0, state: 'running', name: 'Gtr 1' } } },
  };
  await HX.stopAllClips();
  const engineRes = { calls: calls.slice(), playing: HX.T.playing };

  /* Demo mode too */
  calls.length = 0;
  HX.mcp.connected = false;
  HX.S.launched = { t1: { scene: 0, clipId: 'c1', startBeat: 8, len: 8 } };
  await HX.stopAllClips();
  const demoRes = { launched: Object.keys(HX.S.launched), playing: HX.T.playing, calls: calls.slice() };
  console.log(JSON.stringify({ engineRes, demoRes }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["engineRes"]["calls"], [["cue_stop", {"now": False}]])
        self.assertTrue(r["engineRes"]["playing"])
        self.assertEqual(r["demoRes"]["launched"], [])
        self.assertTrue(r["demoRes"]["playing"])
        self.assertEqual(r["demoRes"]["calls"], [])

    def test_back_to_arrangement_lights_only_when_session_differs_survives_reload_and_ignores_stale_polls(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  /* Execute the real bindToggle('btnBackToArr', ...) registration from app.js and click the button */
  const appSrc = fs.readFileSync(path.join(ROOT, 'js/app.js'), 'utf8');
  const bindIdx = appSrc.indexOf("bindToggle('btnBackToArr'");
  const bindEnd = appSrc.indexOf("bindToggle('btnReenableAuto'", bindIdx);
  if (bindIdx < 0 || bindEnd < 0) throw new Error('btnBackToArr binding not found in app.js');
  const bindSnippet = appSrc.slice(bindIdx, bindEnd);
  function bindToggle(id, key, onMsg, offMsg, onClick) {
    const el = HX.$('#' + id);
    if (!el) return;
    el.addEventListener('click', () => {
      if (onClick) { onClick(el); return; }
    });
  }
  eval(bindSnippet);
  const appWired = (els['#btnBackToArr'].listeners.click || []).length > 0;

  const btn = els['#btnBackToArr'];
  HX.cues.syncBackToArr();
  const initialOn = btn.classList.contains('on');
  const initialPressed = btn.getAttribute('aria-pressed');

  /* Plain Arrangement playback: Back to Arrangement stays OFF */
  HX.T.playing = true; HX.T.anchorBeat = 4; HX.T.anchorT = 1000;
  HX.emit('transport');
  const arrangePlayOn = btn.classList.contains('on');

  /* Launching an empty scene while stopped does NOT light Back to Arrangement */
  HX.T.playing = false;
  HX.cues.tracks = {
    t1: { playingSlot: -1, slots: { 0: { slot: 0, state: 'stopped', name: 'Drums 1' } } },
    t2: { playingSlot: -1, slots: { 0: { slot: 0, state: 'stopped', name: 'Gtr 1' } } },
  };
  await HX.launchScene(5); /* row 5 is completely empty */
  const emptySceneOn = btn.classList.contains('on');

  /* Launch a Session clip while rolling: Back to Arrangement lights ON */
  HX.T.playing = true; HX.T.anchorBeat = 4; HX.T.anchorT = 1000;
  await HX.launch('t1', 0);
  HX.cues.apply({
    sample: 96000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', playingSlot: 0, slots: [{ slot: 0, state: 'running', name: 'Drums 1' }] },
      { trackId: 't2', playingSlot: -1, slots: [{ slot: 0, state: 'stopped', name: 'Gtr 1' }] },
    ],
  }, HX.cues._seq());
  const afterLaunchOn = btn.classList.contains('on');
  const afterLaunchPressed = btn.getAttribute('aria-pressed');

  /* Capture sequence BEFORE backToArrangement to simulate an in-flight stale cue_list poll */
  const stalePollSeq = HX.cues._seq();

  /* Click #btnBackToArr (via real app.js click listener!) while clip is playing:
     MUST turn OFF immediately (no stuck .on!), NEVER stop transport, and ignore stale cue_list reply! */
  calls.length = 0;
  btn.click();
  await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
  const rightAfterBta = {
    on: btn.classList.contains('on'),
    pressed: btn.getAttribute('aria-pressed'),
    hasActive: HX.cues.hasActive(),
    playing: HX.T.playing,
    calls: calls.slice(),
  };

  /* Stale in-flight poll with playingSlot: 0 arrives late -> MUST BE IGNORED */
  HX.cues.apply({
    sample: 100000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', playingSlot: 0, slots: [{ slot: 0, state: 'running', name: 'Drums 1' }] },
      { trackId: 't2', playingSlot: -1, slots: [{ slot: 0, state: 'stopped', name: 'Gtr 1' }] },
    ],
  }, stalePollSeq);
  const afterStalePollOn = btn.classList.contains('on');

  /* Real post-BTA stopped poll arrives -> still OFF */
  HX.cues.apply({
    sample: 104000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', playingSlot: -1, slots: [{ slot: 0, state: 'stopped', name: 'Drums 1' }] },
      { trackId: 't2', playingSlot: -1, slots: [{ slot: 0, state: 'stopped', name: 'Gtr 1' }] },
    ],
  }, HX.cues._seq());
  const afterRealStoppedOn = btn.classList.contains('on');

  /* Reload survival test: launch t1:0, stop t1 while rolling, reload cues.js sharing sessionStorage */
  await HX.launch('t1', 0);
  await HX.stopTrackClip('t1');
  const beforeReloadOn = btn.classList.contains('on');

  /* Reload cues.js (fresh memory state, same sessionStorage) */
  loadJs('js/cues.js');
  HX.cues.apply({
    sample: 120000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', playingSlot: -1, slots: [{ slot: 0, state: 'stopped', name: 'Drums 1' }] },
      { trackId: 't2', playingSlot: -1, slots: [{ slot: 0, state: 'stopped', name: 'Gtr 1' }] },
    ],
  });
  const afterReloadOn = btn.classList.contains('on');

  /* Click Back to Arrangement -> reload again -> stays OFF */
  await HX.backToArrangement();
  loadJs('js/cues.js');
  HX.cues.apply({
    sample: 128000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', playingSlot: -1, slots: [{ slot: 0, state: 'stopped', name: 'Drums 1' }] },
      { trackId: 't2', playingSlot: -1, slots: [{ slot: 0, state: 'stopped', name: 'Gtr 1' }] },
    ],
  });
  const afterBtaAndReloadOn = btn.classList.contains('on');

  /* Dedicated engine back-to-arrangement tool is preferred when available */
  HX.mcp.tools.push('session_back_to_arrangement');
  await HX.launch('t2', 0);
  const relit = btn.classList.contains('on');
  calls.length = 0;
  await HX.backToArrangement();
  const dedicatedCalls = calls.slice();
  const finalOn = btn.classList.contains('on');

  console.log(JSON.stringify({
    appWired, initialOn, initialPressed, arrangePlayOn, emptySceneOn,
    afterLaunchOn, afterLaunchPressed, rightAfterBta,
    afterStalePollOn, afterRealStoppedOn,
    beforeReloadOn, afterReloadOn, afterBtaAndReloadOn,
    relit, dedicatedCalls, finalOn,
  }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["appWired"])
        self.assertFalse(r["initialOn"])
        self.assertEqual(r["initialPressed"], "false")
        self.assertFalse(r["arrangePlayOn"])
        self.assertFalse(r["emptySceneOn"])
        self.assertTrue(r["afterLaunchOn"])
        self.assertEqual(r["afterLaunchPressed"], "true")
        self.assertFalse(r["rightAfterBta"]["on"])
        self.assertEqual(r["rightAfterBta"]["pressed"], "false")
        self.assertFalse(r["rightAfterBta"]["hasActive"])
        self.assertTrue(r["rightAfterBta"]["playing"])
        self.assertEqual(r["rightAfterBta"]["calls"], [["cue_stop", {"now": True}]])
        self.assertFalse(r["afterStalePollOn"])
        self.assertFalse(r["afterRealStoppedOn"])
        self.assertTrue(r["beforeReloadOn"])
        self.assertTrue(r["afterReloadOn"])
        self.assertFalse(r["afterBtaAndReloadOn"])
        self.assertTrue(r["relit"])
        self.assertEqual(r["dedicatedCalls"], [["session_back_to_arrangement", {}]])
        self.assertFalse(r["finalOn"])

    def test_launch_clip_and_scene_from_stopped_starts_transport_without_loop_or_insert_jump(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  /* insertBeat is 4 (in arrange host), loop OFF, playhead at 24, stopped:
     launching a Session clip MUST start from 24 (never jump to insertBeat) */
  HX.S.ui.view = 'arrange';
  HX.S.ui.insertBeat = 4;
  HX.S.session.loop = { on: false, start: 8, end: 16 };
  HX.T.playing = false; HX.T.stopBeat = 24; HX.cues.rolling = false;
  HX.cues.tracks = {
    t1: { playingSlot: -1, slots: { 0: { slot: 0, state: 'stopped', name: 'Drums 1' } } },
    t2: { playingSlot: -1, slots: { 0: { slot: 0, state: 'stopped', name: 'Gtr 1' } } },
  };
  await HX.launch('t1', 0);
  const clipStart = { playing: HX.T.playing, anchor: HX.T.anchorBeat, calls: calls.slice() };

  /* Scene launch from stopped starts transport from current playhead without jumping to insertBeat or loop.start */
  calls.length = 0;
  HX.T.playing = false; HX.T.stopBeat = 32; HX.cues.rolling = false;
  await HX.launchScene(0);
  const sceneStart = { playing: HX.T.playing, anchor: HX.T.anchorBeat, calls: calls.slice() };

  /* Demo mode scene launch from stopped starts every track together (none queued) */
  calls.length = 0;
  HX.mcp.connected = false;
  HX.T.playing = false; HX.T.stopBeat = 12;
  await HX.launchScene(0);
  const demoScene = {
    playing: HX.T.playing,
    anchor: HX.T.anchorBeat,
    t1: HX.S.launched.t1,
    t2: HX.S.launched.t2,
  };
  console.log(JSON.stringify({ clipStart, sceneStart, demoScene }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["clipStart"]["playing"])
        self.assertEqual(r["clipStart"]["anchor"], 24)
        self.assertEqual([c[0] for c in r["clipStart"]["calls"]], ["cue_launch", "transport_play"])
        self.assertTrue(r["sceneStart"]["playing"])
        self.assertEqual(r["sceneStart"]["anchor"], 32)
        self.assertEqual([c[0] for c in r["sceneStart"]["calls"]], ["scene_launch", "transport_play"])
        self.assertTrue(r["demoScene"]["playing"])
        self.assertEqual(r["demoScene"]["anchor"], 12)
        self.assertFalse(r["demoScene"]["t1"].get("queued", False))
        self.assertFalse(r["demoScene"]["t2"].get("queued", False))
        self.assertEqual(r["demoScene"]["t1"]["startBeat"], 12)
        self.assertEqual(r["demoScene"]["t2"]["startBeat"], 12)

    def test_double_stop_serializes_cue_stop_transport_stop_locate_and_preserves_grace_window(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  const order = [];
  const gates = {};
  const gate = (name) => new Promise((res) => { gates[name] = () => { order.push(name + '_done'); res({}); }; });

  /* Active Session clip on t1 so double-stop exercises cue_stop -> transport_stop -> locate(0) */
  HX.cues.tracks = {
    t1: { playingSlot: 0, slots: { 0: { slot: 0, state: 'running', name: 'Drums 1' } } },
  };
  ctx._onMcp = (name, args) => {
    if (name === 'cue_stop') {
      order.push('cue_stop_sent:' + !!args.now);
      /* Simulate engine stopping triggers so cue_stop clears active state */
      HX.cues.tracks.t1.playingSlot = -1;
      HX.cues.tracks.t1.slots[0].state = 'stopped';
      return gate('cue_stop');
    }
    return {};
  };
  HX.mcp.stop = () => { order.push('stop_sent'); return gate('stop'); };
  HX.mcp.locate = (sample) => { order.push('locate_' + sample + '_sent'); return gate('locate'); };
  HX.mcp.play = () => { order.push('play_sent'); return Promise.resolve({}); };

  HX.T.playing = true; HX.T.anchorBeat = 20; HX.T.anchorT = 1000;
  nowMs = 2000; /* beat 22 */
  const p1 = HX.stop();
  const afterFirst = { playing: HX.T.playing, pos: HX.pos(), order: order.slice() };

  /* Rapid second stop while cue_stop is still in flight; also advance clock 100ms so locate's graceUntil is 4100 */
  nowMs = 2100;
  const p2 = HX.stop();
  const graceBeforeResolve = HX.T.graceUntil; /* 2100 + 2000 = 4100 */
  const whileCueStopInFlight = order.slice();

  const flushMicro = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); };

  /* Release cue_stop -> transport_stop starts next (NOT locate yet!) */
  gates.cue_stop();
  await flushMicro();
  const whileStopInFlight = order.slice();

  /* Record T.graceUntil synchronously inside sent() (via liveEngine.kick) BEFORE p2's locate bumps it again — catches M5! */
  let graceInsideStopSent = null;
  HX.liveEngine.kick = () => { if (nowMs === 2150 && graceInsideStopSent === null) graceInsideStopSent = HX.T.graceUntil; };
  /* Release transport_stop -> sent() runs at nowMs=2150; MUST NOT shorten graceUntil from 4100 down to 2750! */
  nowMs = 2150;
  gates.stop();
  await flushMicro();
  const graceAfterStopSent = HX.T.graceUntil;
  const whileLocateInFlight = order.slice();

  /* Queue HX.play() while locate(0) is still in flight -> must wait for locate(0) to finish! */
  const p3 = HX.play();
  const beforeLocateDone = order.slice();
  gates.locate();
  await Promise.all([p1, p2, p3]);
  console.log(JSON.stringify({
    afterFirst, whileCueStopInFlight, whileStopInFlight, whileLocateInFlight,
    beforeLocateDone, finalOrder: order, graceBeforeResolve, graceInsideStopSent, graceAfterStopSent,
  }));
})();
"""
        r = _run_node(script)
        self.assertFalse(r["afterFirst"]["playing"])
        self.assertEqual(r["afterFirst"]["pos"], 22)
        self.assertEqual(r["whileCueStopInFlight"], ["cue_stop_sent:true"])
        self.assertEqual(r["whileStopInFlight"], ["cue_stop_sent:true", "cue_stop_done", "stop_sent"])
        self.assertEqual(
            r["whileLocateInFlight"],
            ["cue_stop_sent:true", "cue_stop_done", "stop_sent", "stop_done", "locate_0_sent"],
        )
        # sent() must NOT shrink graceUntil below the 2000ms window set for locate (checked right inside sent()!)
        self.assertIsNotNone(r["graceInsideStopSent"])
        self.assertGreaterEqual(r["graceInsideStopSent"], r["graceBeforeResolve"])
        self.assertGreaterEqual(r["graceAfterStopSent"], r["graceBeforeResolve"])
        # HX.play() waits behind in-flight locate(0)
        self.assertNotIn("play_sent", r["beforeLocateDone"])
        self.assertEqual(
            r["finalOrder"],
            ["cue_stop_sent:true", "cue_stop_done", "stop_sent", "stop_done", "locate_0_sent", "locate_done", "play_sent"],
        )

    def test_session_to_arrangement_recording_past_song_end_trims_loops_and_atomic_undo(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  /* Track engine undo stack so we verify 1 app undo step undoes ALL capture+resize engine steps
     and leaves prior region edits undoable! */
  let nextReg = 1;
  const engUndoStack = ['mute region'];
  const engRedoStack = [];
  const refreshed = [];
  HX.refreshRegions = async (tids) => { refreshed.push(tids.slice().sort()); };
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      engUndoStack.push('capture cue to arrangement');
      engRedoStack.length = 0;
      const lenSamples = args.slot === 0 ? 96000 : 192000;
      return {
        trackId: args.track_id, slot: args.slot, regionId: 'reg-' + (nextReg++),
        startSample: args.at_sample, lengthSamples: lenSamples, endSample: args.at_sample + lenSamples,
      };
    }
    if (name === 'region_resize_samples') {
      engUndoStack.push('resize region');
      engRedoStack.length = 0;
      return { regionId: args.regionId, resized: true, startSample: args.startSample, endSample: args.endSample };
    }
    if (name === 'session_undo') {
      const before = engUndoStack.length;
      const popped = engUndoStack.pop();
      if (popped) engRedoStack.push(popped);
      return { undoDepthBefore: before, undoDepthAfter: engUndoStack.length, nextRedo: popped || '', nextUndo: engUndoStack[engUndoStack.length - 1] || '' };
    }
    if (name === 'session_redo') {
      const before = engRedoStack.length;
      const popped = engRedoStack.pop();
      if (popped) engUndoStack.push(popped);
      return { redoDepthBefore: before, redoDepthAfter: engRedoStack.length, nextUndo: popped || '', nextRedo: engRedoStack[engRedoStack.length - 1] || '' };
    }
    if (name === 'track_get_regions') return { regions: [] };
    return {};
  };

  /* Prior edit on S.history */
  HX.S.history.push({ label: 'Mute prior clip', ops: [{ trackId: 't2', param: 'regionMute', key: 'r0', before: false, after: true }], source: 'you', t: 1 });

  HX.cues.apply({
    sample: 1728000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [
      {
        trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: -1,
        slots: [
          { slot: 0, name: 'Drums 1', state: 'stopped', quantize: 'bar', beats: 4, followAction: 'again' },
          { slot: 1, name: 'Drums 2', state: 'stopped', quantize: 'bar', beats: 8, followAction: 'none' },
        ],
      },
      {
        trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1,
        slots: [
          { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 2.0, beats: 4, followAction: 'again' },
          { slot: 1, name: 'Gtr 2', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'none' },
        ],
      },
    ],
  });

  HX.locate(72); /* past original song end 64: lengthBeats MUST remain 64 until regions land */
  const lenAfterLocate = HX.S.session.lengthBeats;
  HX.toggleRec();
  await HX.launchScene(0);

  nowMs = 1250;
  HX.cues.apply({
    sample: 1740000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: 0, slots: [
        { slot: 0, name: 'Drums 1', state: 'running', quantize: 'bar', beats: 4, positionFraction: 0.125, followAction: 'again' },
        { slot: 1, name: 'Drums 2', state: 'stopped', quantize: 'bar', beats: 8, followAction: 'none' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
        { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 2.0, beats: 4, positionFraction: 0.125, followAction: 'again' },
        { slot: 1, name: 'Gtr 2', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'none' },
      ] },
    ],
  }, HX.cues._seq());

  /* Scene 1 loops for 8 beats (72 -> 80), then Scene 2 launches at beat 80 */
  nowMs = 5000;
  await HX.launchScene(1);
  nowMs = 5250;
  HX.cues.apply({
    sample: 1932000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: 1, slots: [
        { slot: 0, name: 'Drums 1', state: 'stopped', quantize: 'bar', beats: 4, followAction: 'again' },
        { slot: 1, name: 'Drums 2', state: 'running', quantize: 'bar', beats: 8, positionFraction: 0.0625, followAction: 'none' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 1, slots: [
        { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 2.0, beats: 4, followAction: 'again' },
        { slot: 1, name: 'Gtr 2', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.0625, followAction: 'none' },
      ] },
    ],
  }, HX.cues._seq());

  /* Stop at beat 84 (2016000) */
  nowMs = 7000;
  const res = await HX.stop();
  const histAfterRec = HX.S.history.map((h) => h.label);
  const lenAfterRec = HX.S.session.lengthBeats;
  const engStackAfterRec = engUndoStack.slice();

  /* ONE Cmd+Z (HX.undo()) undoes ALL 8 engine steps (6 captures + 2 resizes) and restores prior lengthBeats & engine stack! */
  await HX.undo();
  const afterUndo = {
    histLabels: HX.S.history.map((h) => h.label),
    futureLabels: HX.S.future.map((h) => h.label),
    engUndoTop: engUndoStack[engUndoStack.length - 1],
    engUndoLen: engUndoStack.length,
    lenBeats: HX.S.session.lengthBeats,
  };

  /* Redo brings all 8 engine steps back */
  await HX.redo();
  const afterRedo = {
    histLabels: HX.S.history.map((h) => h.label),
    engUndoLen: engUndoStack.length,
    lenBeats: HX.S.session.lengthBeats,
  };

  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const resizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);
  console.log(JSON.stringify({
    lenAfterLocate, res, captures, resizes, refreshed,
    histAfterRec, lenAfterRec, engStackAfterRecLen: engStackAfterRec.length,
    afterUndo, afterRedo,
  }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["lenAfterLocate"], 64)
        self.assertEqual(r["res"]["written"], 6)
        self.assertEqual(sorted(r["res"]["trackIds"]), ["t1", "t2"])
        self.assertEqual(r["refreshed"][0], ["t1", "t2"])
        self.assertGreaterEqual(r["lenAfterRec"], 100)
        by_track = {"t1": [], "t2": []}
        for c in r["captures"]:
            by_track[c["track_id"]].append((c["slot"], c["at_sample"]))
        self.assertEqual(by_track["t1"], [(0, 1728000), (0, 1824000), (1, 1920000)])
        self.assertEqual(by_track["t2"], [(0, 1728000), (0, 1824000), (1, 1920000)])
        self.assertEqual(len(r["resizes"]), 2)
        for rz in r["resizes"]:
            self.assertEqual(rz["startSample"], 1920000)
            self.assertEqual(rz["endSample"], 2016000)
        # ONE history entry added on top of prior edit
        self.assertEqual(len(r["histAfterRec"]), 2)
        self.assertIn("Record Session to Arrangement (6 clips)", r["histAfterRec"][1])
        # Engine had 1 prior + 6 capture + 2 resize = 9 steps; ONE HX.undo() returns to exact prior 'mute region'!
        self.assertEqual(r["engStackAfterRecLen"], 9)
        self.assertEqual(r["afterUndo"]["histLabels"], ["Mute prior clip"])
        self.assertEqual(r["afterUndo"]["engUndoLen"], 1)
        self.assertEqual(r["afterUndo"]["engUndoTop"], "mute region")
        self.assertEqual(r["afterUndo"]["lenBeats"], 64)
        self.assertEqual(r["afterRedo"]["engUndoLen"], 9)
        self.assertEqual(r["afterRedo"]["lenBeats"], r["lenAfterRec"])

    def test_stale_cue_list_poll_after_stop_never_duplicates_recorded_region(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 192000 };
    }
    return { resized: true };
  };
  HX.cues.apply({
    sample: 96000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  });
  HX.locate(4);
  HX.toggleRec();
  await HX.launch('t2', 0);
  const seqBeforeStop = HX.cues._seq();
  nowMs = 1500;
  HX.cues.apply({
    sample: 120000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.125, followAction: 'again' },
    ] }],
  }, seqBeforeStop);

  /* Stop at beat 6 (T.rec remains TRUE, matching real UX) */
  nowMs = 2000;
  await HX.stop();

  /* Stale in-flight poll (from before stop) returns rolling: true, slot 0 still running! */
  HX.cues.apply({
    sample: 140000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.229, followAction: 'again' },
    ] }],
  }, seqBeforeStop);
  /* Even a post-stop poll returning engine still declicking (r.rolling: true) while HX.T.playing is false MUST NOT reopen */
  HX.cues.apply({
    sample: 144000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.25, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  /* Final stopped poll arrives */
  HX.cues.apply({
    sample: 146000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  if (HX.cues.arrRec.flushing) await HX.cues.arrRec.flushing;

  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);

  /* Phase 2 (catches M1: pollSeq < stopSeq when HX.T.rec && HX.T.playing && r.rolling are ALL still true):
     Rolling with t2:0 active -> Rec OFF (bumps stopSeq, flushes) -> Rec ON immediately while still rolling ->
     stale in-flight poll from BEFORE Rec OFF arrives with r.rolling=true & slot 0 running -> MUST be dropped! */
  calls.length = 0;
  HX.T.rec = false;
  await HX.locate(4);
  HX.toggleRec();
  nowMs = 3000;
  await HX.launch('t2', 0);
  const seqBeforeRecOff = HX.cues._seq();
  nowMs = 3500;
  HX.cues.apply({
    sample: 120000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.125, followAction: 'again' },
    ] }],
  }, seqBeforeRecOff);
  /* Clear tracks' playingSlot locally as if clip stopped on engine right as Rec toggled OFF -> ON */
  HX.cues.tracks.t2.playingSlot = -1;
  HX.cues.tracks.t2.slots[0].state = 'stopped';
  nowMs = 4000;
  HX.toggleRec(); /* OFF: bumps stopSeq and flushes */
  if (HX.cues.arrRec.flushing) await HX.cues.arrRec.flushing;
  HX.toggleRec(); /* back ON while HX.T.playing === true! */
  /* Stale poll issued BEFORE Rec OFF arrives while T.rec===true && T.playing===true && r.rolling===true */
  HX.cues.apply({
    sample: 140000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.229, followAction: 'again' },
    ] }],
  }, seqBeforeRecOff);
  const activeAfterStaleWhileRolling = Object.keys(HX.cues.arrRec.active);

  console.log(JSON.stringify({ captures, openKeys: Object.keys(HX.cues.arrRec.active), activeAfterStaleWhileRolling }));
})();
"""
        r = _run_node(script)
        # Exactly ONE capture — stale polls never reopened or duplicated it
        self.assertEqual(len(r["captures"]), 1)
        self.assertEqual(r["captures"][0], {"track_id": "t2", "slot": 0, "at_sample": 96000})
        self.assertEqual(r["openKeys"], [])
        self.assertEqual(r["activeAfterStaleWhileRolling"], [])

    def test_retrigger_splits_without_overlap_and_cancelled_or_pending_queued_launch_writes_zero(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 192000 };
    }
    return { resized: true };
  };
  HX.cues.apply({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  });

  /* (a) Cancelled quantized launch: start rolling, enable Rec, launch mid-bar (queued for bar 2 = beat 4),
     immediately cancel via stopTrackClip (even if engine briefly reports waiting_to_stop until bar 2),
     roll past bar 2 to beat 8, turn Rec OFF -> MUST write 0 regions */
  HX.T.playing = true; HX.T.anchorBeat = 1; HX.T.anchorT = 1000;
  HX.toggleRec();
  nowMs = 1500; /* beat 2 */
  await HX.launch('t2', 0); /* queued for bar 2 = beat 4 */
  HX.cues.apply({
    sample: 48000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'waiting_to_start', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  await HX.stopTrackClip('t2'); /* cancelled! */
  /* Engine 0.5.0 may report waiting_to_stop until bar 2 after cancelling a queued clip: MUST NOT open a phantom record! */
  HX.cues.apply({
    sample: 36000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'waiting_to_stop', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  HX.cues.apply({
    sample: 100000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  nowMs = 4500; /* beat 8 */
  HX.toggleRec();
  if (HX.cues.arrRec.flushing) await HX.cues.arrRec.flushing;
  const cancelledCaptures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').length;

  /* (b) Pending Global Quantize 4 Bars launch turned OFF before bar 5 -> MUST write 0 phantom regions */
  HX.S.ui.globalQuant = '4 Bars';
  HX.cues.tracks.t2.slots[0].quantize = 'global';
  HX.T.anchorBeat = 1; HX.T.anchorT = 5000;
  nowMs = 5500; /* beat 2 */
  HX.toggleRec();
  await HX.launch('t2', 0); /* queued for beat 16 (bar 5) */
  const queuedExpected = HX.cues.arrRec.queued.t2 && HX.cues.arrRec.queued.t2.expectedStartSample;
  nowMs = 8000; /* beat 7 (< beat 16) */
  HX.toggleRec();
  if (HX.cues.arrRec.flushing) await HX.cues.arrRec.flushing;
  const pending4BarCaptures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').length;

  /* (c) Re-trigger: launch t2:0 from stopped at beat 0, roll to beat 2, re-trigger t2:0 (queued for beat 4),
     confirm re-trigger at beat 4.5, stop at beat 6 -> 2 non-overlapping regions: [0..4] and [4..6]! */
  calls.length = 0;
  HX.S.ui.globalQuant = '1 Bar';
  HX.cues.tracks.t2.slots[0].quantize = 'bar';
  HX.T.playing = false; HX.T.stopBeat = 0; HX.cues.rolling = false;
  nowMs = 10000;
  HX.toggleRec();
  await HX.launch('t2', 0); /* active from sample 0 */
  nowMs = 11000; /* beat 2 = 48000 */
  HX.cues.apply({
    sample: 48000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.25, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  await HX.launch('t2', 0); /* re-trigger queued for beat 4 = 96000 */
  nowMs = 12250; /* beat 4.5 = 108000, wrapped fraction 0.0625 */
  HX.cues.apply({
    sample: 108000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.0625, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  nowMs = 13000; /* beat 6 = 144000 */
  await HX.stop();

  const retriggerCaptures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const retriggerResizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);
  console.log(JSON.stringify({ cancelledCaptures, queuedExpected, pending4BarCaptures, retriggerCaptures, retriggerResizes }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["cancelledCaptures"], 0)
        self.assertEqual(r["queuedExpected"], 384000)  # beat 16 at 120 BPM / 48 kHz = 8s = 384000
        self.assertEqual(r["pending4BarCaptures"], 0)
        # Re-trigger: [0..96000] and [96000..144000], zero overlap!
        self.assertEqual(r["retriggerCaptures"], [
            {"track_id": "t2", "slot": 0, "at_sample": 0},
            {"track_id": "t2", "slot": 0, "at_sample": 96000},
        ])
        self.assertEqual(r["retriggerResizes"], [
            {"regionId": "r1", "startSample": 0, "endSample": 96000},
            {"regionId": "r2", "startSample": 96000, "endSample": 144000},
        ])

    def test_punch_in_trims_head_preserving_phase_instead_of_shifting_clip(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 384000 };
    }
    return { resized: true };
  };
  HX.S.session.loop = { on: false, start: 8, end: 16 }; /* Punch window: beat 8 (192000) .. beat 16 (384000) */
  HX.T.punchIn = true; HX.T.punchOut = true;
  HX.cues.apply({
    sample: 96000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'none' },
    ] }],
  });
  HX.locate(4); /* clip launched at beat 4 = 96000 samples (4 beats BEFORE Punch In!) */
  HX.toggleRec();
  await HX.launch('t2', 0);
  nowMs = 1500;
  HX.cues.apply({
    sample: 120000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.0625, followAction: 'none' },
    ] }],
  }, HX.cues._seq());
  /* Turn Arrangement Record OFF at beat 20 while still rolling */
  nowMs = 9000;
  HX.toggleRec();
  await HX.cues.arrRec.flushing;
  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const resizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);
  console.log(JSON.stringify({ captures, resizes, playing: HX.T.playing, rec: HX.T.rec }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["playing"])
        self.assertFalse(r["rec"])
        # Clip MUST be placed at launch sample 96000 (beat 4), then head-trimmed to 192000 (beat 8) & tail-trimmed to 384000 (beat 16)
        # so the engine's region->trim_to sets sourceStartSamples = 96000 (4 beats), preserving exact phase!
        self.assertEqual(r["captures"], [{"track_id": "t2", "slot": 0, "at_sample": 96000}])
        self.assertEqual(r["resizes"], [{"regionId": "r1", "startSample": 192000, "endSample": 384000}])

    def test_tempo_map_bar_snapping_across_tempo_and_meter_changes(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
loadJs('js/timemap.js');
loadJs('js/tempogrid.js');
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 192000 };
    }
    return { resized: true };
  };
  /* Tempo + REAL meter map change:
     Bars 1..4: 100 BPM in 3/4 (12 beats = 7.2s = 345600 samples)
     Bar 5+:    150 BPM in 5/4 (each bar = 5 beats = 2.0s = 96000 samples)
     Bar 5 = 345600, Bar 6 = 441600, Bar 7 = 537600!
     Also keep S.session.meter = [4, 4] while HX.grid has 3/4 at bar 1 so recBarBeats() MUST read HX.grid (catches M9!). */
  HX.S.session.tempo = 100;
  HX.S.session.meter = [4, 4];
  HX.S.session.lengthBeats = 10; /* short so flush expands lengthBeats using recBarBeats() (3, not 4!) */
  HX.grid.set({
    tempos: [
      { beat: 0, bpm: 100, bpmEnd: 100, ramped: false },
      { beat: 12, bpm: 150, bpmEnd: 150, ramped: false },
    ],
    meters: [
      { bar: 1, divisionsPerBar: 3, noteValue: 4 },
      { bar: 5, divisionsPerBar: 5, noteValue: 4 },
    ],
  });
  const tm = HX.grid.get();
  const bar5Sample = Math.round(tm.beatToSec(tm.barToBeat(5)) * 48000); /* 345600 */
  const bar6Sample = Math.round(tm.beatToSec(tm.barToBeat(6)) * 48000); /* 441600 (5/4 @ 150 BPM!) */
  const bar7Sample = Math.round(tm.beatToSec(tm.barToBeat(7)) * 48000); /* 537600 */

  HX.cues.apply({
    sample: bar5Sample, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 2.0, beats: 5, followAction: 'again' },
    ] }],
  });

  /* Rolling at bar 5 + 0.2s (355200 samples) */
  HX.T.playing = true;
  HX.T.anchorBeat = HX.secToBeats((bar5Sample + 9600) / 48000);
  HX.T.anchorT = 1000;
  nowMs = 1000;
  HX.toggleRec();
  await HX.launch('t2', 0); /* quantized 'bar' in 5/4 @ 150 BPM -> MUST schedule for bar 6 (441600)! */

  /* Poll confirms clip running just after bar 6 (446000) */
  nowMs = 2892;
  HX.cues.apply({
    sample: bar6Sample + 4400, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 2.0, beats: 5, positionFraction: 4400 / 96000, followAction: 'again' },
    ] }],
  }, HX.cues._seq());

  /* Quantized stop requested mid-bar-6 -> MUST snap end to exact 5/4 bar 7 (537600) even when poll arrives 220ms late! */
  nowMs = 3500;
  HX.stopTrackClip('t2');
  HX.cues.apply({
    sample: bar7Sample + 10560, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 2.0, beats: 5, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  HX.toggleRec();
  await HX.cues.arrRec.flushing;

  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const resizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);
  console.log(JSON.stringify({ bar5Sample, bar6Sample, bar7Sample, lenAfter: HX.S.session.lengthBeats, captures, resizes }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["bar5Sample"], 345600)
        self.assertEqual(r["bar6Sample"], 441600)
        self.assertEqual(r["bar7Sample"], 537600)
        # 537600 samples = 11.2s = 18.6667 view beats at 100 BPM; bar=3 (from 3/4 meter in HX.grid, NOT 4!) -> ceil((18.667 + 12)/3)*3 = 33 (with bar=4 it would be 36!)
        self.assertEqual(r["lenAfter"], 33)
        self.assertEqual(r["captures"], [{"track_id": "t2", "slot": 0, "at_sample": 441600}])
        self.assertEqual(r["resizes"], [{"regionId": "r1", "startSample": 441600, "endSample": 537600}])

    def test_midi_resize_recovery_bbt_fallback_toast_and_loop_advancement_without_backwards_loop(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
loadJs('js/timemap.js');
loadJs('js/tempogrid.js');
(async () => {
  /* Put source MIDI clip on t1 so C.fraction / slotLenSecAt resolves length even when cue_list omits lengthSeconds & beats */
  HX.S.session.tracks[0].clips.push({ id: 'src-m1', name: 'Drums 1', kind: 'midi', start: 0, len: 4, lenS: 96000 });
  HX.refreshRegions = async () => {};

  let mode = 'recover';
  let capCount = 0;
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      capCount++;
      /* Engine 0.5.0 MIDI bug: returns orphaned regionId and stale earlier startSample=0 (< at_sample!) */
      return { trackId: args.track_id, slot: args.slot, regionId: 'orphan-' + capCount, startSample: 0, lengthSamples: 96000 };
    }
    if (name === 'track_get_regions') {
      return { regions: [{ regionId: 'real-midi-' + capCount, name: 'Drums 1', startSample: 192000 + (capCount - 1) * 96000, lengthSamples: 96000 }] };
    }
    if (name === 'region_resize_samples') {
      if (args.regionId.startsWith('orphan-')) throw new Error('Region has no playlist');
      if (mode === 'bbt' || mode === 'fail') throw new Error('Samples resize unsupported');
      return { regionId: args.regionId, resized: true };
    }
    if (name === 'region_resize_bbt') {
      if (mode === 'fail') throw new Error('BBT resize failed');
      return { regionId: args.regionId, resized: true };
    }
    return {};
  };

  /* Verify C.fraction animates MIDI slot with no lengthSeconds/beats by resolving regionId */
  HX.cues.apply({
    sample: 192000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: 0, slots: [
      { slot: 0, name: 'Drums 1', regionId: 'src-m1', state: 'running', quantize: 'bar', positionFraction: 0.25, followAction: 'again' },
    ] }],
  });
  const midiFrac = HX.cues.fraction(HX.cues.slot('t1', 0));

  /* Case A: 6 beats played of a 4-beat looping MIDI clip -> MUST advance forward (2 copies: 192000, 288000),
     never loop backwards on startSample:0, and recover real-midi-2 to trim copy 2 to 336000! */
  HX.cues.apply({
    sample: 192000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: -1, slots: [
      { slot: 0, name: 'Drums 1', regionId: 'src-m1', state: 'stopped', quantize: 'bar', followAction: 'again' },
    ] }],
  });
  HX.locate(8); /* 192000 */
  HX.toggleRec();
  await HX.launch('t1', 0);
  nowMs = 4000; /* +3s = 6 beats -> beat 14 = 336000 */
  const resA = await HX.stop();
  const capA = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const rzA = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);

  /* Case B: region_resize_samples fails on recovered ID too -> falls back to region_resize_bbt! */
  calls.length = 0; toasts.length = 0; mode = 'bbt';
  HX.locate(8);
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  await HX.launch('t1', 0);
  nowMs = 5000; /* +1s = 2 beats -> beat 10 = 240000 */
  const resB = await HX.stop();
  const bbtCalls = calls.filter((c) => c[0] === 'region_resize_bbt').map((c) => c[1]);

  /* Case C: BOTH resize tools fail -> NEVER swallowed, shows one-sentence error toast! */
  calls.length = 0; toasts.length = 0; mode = 'fail';
  HX.locate(8);
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  await HX.launch('t1', 0);
  nowMs = 6000; /* +1s = 2 beats */
  const resC = await HX.stop();
  const errToasts = toasts.slice();

  console.log(JSON.stringify({ midiFrac, resA, capA, rzA, resB, bbtCalls, resC, errToasts }));
})();
"""
        r = _run_node(script)
        self.assertIsNotNone(r["midiFrac"])
        self.assertAlmostEqual(r["midiFrac"], 0.25, places=2)
        # Case A: 2 forward copies (192000, 288000), never looped backwards on stale startSample:0
        self.assertEqual(r["resA"]["written"], 2)
        self.assertEqual(r["capA"], [
            {"track_id": "t1", "slot": 0, "at_sample": 192000},
            {"track_id": "t1", "slot": 0, "at_sample": 288000},
        ])
        # First attempt on orphan-2 threw "Region has no playlist", second succeeded on real-midi-2!
        self.assertEqual(r["rzA"][0]["regionId"], "orphan-2")
        self.assertEqual(r["rzA"][1], {"regionId": "real-midi-2", "startSample": 288000, "endSample": 336000})
        # Case B: fell back to region_resize_bbt
        self.assertEqual(len(r["bbtCalls"]), 1)
        self.assertEqual(r["bbtCalls"][0]["startBar"], 3)
        self.assertEqual(r["bbtCalls"][0]["endBar"], 3)
        self.assertEqual(r["bbtCalls"][0]["endBeat"], 3)
        # Case C: never swallowed, toasted clear error
        self.assertEqual(len(r["resC"]["resizeErrors"]), 1)
        self.assertTrue(any("Could not trim recorded clip on Drums" in t for t in r["errToasts"]))

    def test_demo_mode_capture_mid_playback_punch_in_back_to_arr_and_undo(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  HX.mcp.connected = false;
  HX.S.session.tracks[0].clips.push({ id: 'c1', name: 'Drums 1', kind: 'midi', start: 0, len: 8, notes: [] });
  HX.S.session.tracks[1].clips.push({ id: 'c2', name: 'Gtr 1', kind: 'audio', start: 0, len: 8, peaks: [] });
  HX.locate(0);
  /* Launch Scene 0 BEFORE enabling Rec, then punch Rec ON mid-playback at beat 2, then click Back to Arrangement at beat 6 */
  await HX.launchScene(0);
  nowMs = 2000; /* beat 2 */
  HX.toggleRec();
  nowMs = 4000; /* beat 6 */
  await HX.backToArrangement();
  const afterRec = {
    t1Clips: HX.S.session.tracks[0].clips.length,
    t2Clips: HX.S.session.tracks[1].clips.length,
    newClip: HX.S.session.tracks[1].clips[1],
    histLen: HX.S.history.length,
    playing: HX.T.playing,
  };
  await HX.undo();
  const afterUndo = { t1Clips: HX.S.session.tracks[0].clips.length, t2Clips: HX.S.session.tracks[1].clips.length };
  await HX.redo();
  const afterRedo = { t1Clips: HX.S.session.tracks[0].clips.length, t2Clips: HX.S.session.tracks[1].clips.length };
  console.log(JSON.stringify({ afterRec, afterUndo, afterRedo }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["afterRec"]["playing"])
        self.assertEqual(r["afterRec"]["t1Clips"], 2)
        self.assertEqual(r["afterRec"]["t2Clips"], 2)
        self.assertAlmostEqual(r["afterRec"]["newClip"]["start"], 2.0, places=2)
        self.assertAlmostEqual(r["afterRec"]["newClip"]["len"], 4.0, places=2)
        self.assertAlmostEqual(r["afterRec"]["newClip"]["offset"], 2.0, places=2)
        self.assertEqual(r["afterRec"]["histLen"], 1)
        self.assertEqual(r["afterUndo"], {"t1Clips": 1, "t2Clips": 1})
        self.assertEqual(r["afterRedo"], {"t1Clips": 2, "t2Clips": 2})

    def test_engine_side_arrangement_record_tool_preferred_when_available(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  HX.mcp.tools.push('session_set_arrangement_record');
  HX.cues.apply({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  });
  HX.toggleRec();
  await HX.launch('t2', 0);
  nowMs = 3000;
  await HX.stop();                                   // Stop switches Record off, in the engine too
  const engRecCalls = calls.filter((c) => c[0] === 'session_set_arrangement_record').map((c) => c[1]);
  const appCaptureCalls = calls.filter((c) => c[0] === 'cue_capture_to_arrangement');
  console.log(JSON.stringify({ hasEngine: HX.cues.hasEngineArrRec(), engRecCalls, appCaptureCount: appCaptureCalls.length }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["hasEngine"])
        self.assertEqual(r["engRecCalls"], [{"enabled": True}, {"enabled": False}])
        self.assertEqual(r["appCaptureCount"], 0)


    def test_midbar_launch_from_stopped_waits_for_running_without_phantom_sliver(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 192000 };
    }
    return { resized: true };
  };
  HX.cues.apply({
    sample: 48000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  });
  /* Stopped mid-bar at beat 2 (48000 samples); launch bar-quantized clip while Rec is ON */
  HX.locate(2);
  HX.toggleRec();
  await HX.launch('t2', 0);
  /* Catches M8: mid-bar fromStopped launch MUST be in rec.queued (NOT rec.active!) before bar 2 */
  const activeRightAfterMidbarLaunch = Object.keys(HX.cues.arrRec.active);
  const queuedRightAfterMidbarLaunch = Object.keys(HX.cues.arrRec.queued);
  /* Engine rolls, but slot is waiting_to_start until bar 2 (beat 4 = 96000) */
  nowMs = 1100;
  HX.cues.apply({
    sample: 52800, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'waiting_to_start', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  const compDuringWait = HX.cues.arrRec.completed.length;
  /* Stopping DURING waiting_to_start before bar 2 MUST write 0 regions (also catches M8!) */
  nowMs = 1200;
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  const stopDuringWaitCaptures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').length;

  /* Now repeat mid-bar launch and let it cross bar 2 into running -> 1 clean region [96000..144000] */
  calls.length = 0;
  HX.locate(2);
  nowMs = 1500;
  await HX.launch('t2', 0);
  nowMs = 1600;
  HX.cues.apply({
    sample: 52800, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'waiting_to_start', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  /* Bar 2 (beat 4 = 96000): clip enters running */
  nowMs = 2700;
  HX.cues.apply({
    sample: 105600, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.05, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  /* Stop at beat 6 (144000) */
  nowMs = 3500;
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const resizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);
  console.log(JSON.stringify({
    activeRightAfterMidbarLaunch, queuedRightAfterMidbarLaunch, compDuringWait, stopDuringWaitCaptures, captures, resizes,
  }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["activeRightAfterMidbarLaunch"], [])
        self.assertEqual(r["queuedRightAfterMidbarLaunch"], ["t2"])
        self.assertEqual(r["compDuringWait"], 0)
        self.assertEqual(r["stopDuringWaitCaptures"], 0)
        self.assertEqual(r["captures"], [{"track_id": "t2", "slot": 0, "at_sample": 96000}])
        self.assertEqual(r["resizes"], [{"regionId": "r1", "startSample": 96000, "endSample": 144000}])


    def test_loop_range_wrap_preserves_continuous_take_and_from_session_engages_engine_loop(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 384000 };
    }
    return { resized: true };
  };
  /* (1) Launching from stopped with Loop ON MUST engage engine loop (liveEngine.loop(true)) just like plain Play */
  HX.S.session.loop = { on: true, start: 40, end: 48 }; /* 960000 .. 1152000 at 120 BPM / 48 kHz */
  HX.T.playing = false; HX.T.stopBeat = 40; HX.cues.rolling = false;
  HX.cues.apply({
    sample: 960000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: -1, slots: [
        { slot: 0, name: 'Drums 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
        { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
      ] },
    ],
  });
  calls.length = 0;
  await HX.launch('t2', 0);
  const fromSessionLoopCalls = calls.slice();

  /* (2) Loop wrap during Session->Arrangement capture (poll observes wrap):
     Loop [40..48] (960000..1152000). Launch t1:0 & t2:0 at bar 12 (beat 44 = 1056000),
     roll to beat 47.5 (1140000), wrap to beat 40.5 (972000), stop at beat 42 (1008000).
     MUST close pass 1 at loop.end (1152000) AND open continuous pass 2 at loop.start (960000..1008000)! */
  calls.length = 0;
  HX.T.playing = false; HX.T.stopBeat = 44; HX.cues.rolling = false;
  HX.T.rec = false;
  HX.toggleRec();
  nowMs = 1000;
  await HX.launchScene(0);
  nowMs = 2750; /* beat 47.5 = 1140000 */
  HX.cues.apply({
    sample: 1140000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: 0, slots: [
        { slot: 0, name: 'Drums 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.22, followAction: 'again' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
        { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.22, followAction: 'again' },
      ] },
    ],
  }, HX.cues._seq());
  /* Transport wraps past beat 48 -> beat 40.5 (972000) */
  nowMs = 3250;
  HX.T.anchorBeat = 40.5; HX.T.anchorT = 3250;
  HX.cues.apply({
    sample: 972000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: 0, slots: [
        { slot: 0, name: 'Drums 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.28, followAction: 'again' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
        { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.28, followAction: 'again' },
      ] },
    ],
  }, HX.cues._seq());
  nowMs = 4000; /* beat 42 = 1008000 */
  HX.mcp.stop = async () => { calls.push(['transport_stop', {}]); return { sample: 1008000, rolling: false }; };
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  const wrapCaps = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const wrapResizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);

  /* (3) Stop IMMEDIATELY after wrap BEFORE cue_list polls the wrapped sample (stop sample 984000 < launchSample 1056000):
     MUST STILL preserve pass 1 [1056000..1152000] AND pass 2 [960000..984000], NEVER drop the take! */
  calls.length = 0;
  HX.T.playing = false; HX.T.stopBeat = 44; HX.cues.rolling = false;
  nowMs = 5000;
  await HX.launch('t2', 0);
  nowMs = 6750; /* beat 47.5 */
  HX.cues.apply({
    sample: 1140000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
        { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.22, followAction: 'again' },
      ] },
    ],
  }, HX.cues._seq());
  /* Transport wraps to beat 41 (984000) and user stops before next cue_list poll */
  nowMs = 7500;
  HX.T.anchorBeat = 41; HX.T.anchorT = 7500;
  HX.mcp.stop = async () => { calls.push(['transport_stop', {}]); return { sample: 984000, rolling: false }; };
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  const fastWrapCaps = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const fastWrapResizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);

  /* (4) Launched AT loop.start (960000), rolls to 1140000, wraps to 972000 (> launchSample, < lastPollSample!),
     and stops BEFORE next cue_list poll: MUST STILL preserve pass 1 [960000..1152000] AND pass 2 [960000..972000]! */
  calls.length = 0;
  HX.T.playing = false; HX.T.stopBeat = 40; HX.cues.rolling = false;
  nowMs = 9000;
  await HX.launch('t2', 0);
  nowMs = 12750; /* beat 47.5 = 1140000 */
  HX.cues.apply({
    sample: 1140000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
        { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.468, followAction: 'again' },
      ] },
    ],
  }, HX.cues._seq());
  nowMs = 13250; /* wrapped to beat 40.5 = 972000 (> launchSample 960000, < lastPollSample 1140000) */
  HX.T.anchorBeat = 40.5; HX.T.anchorT = 13250;
  HX.mcp.stop = async () => { calls.push(['transport_stop', {}]); return { sample: 972000, rolling: false }; };
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  const loopStartWrapCaps = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const loopStartWrapResizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);

  console.log(JSON.stringify({ fromSessionLoopCalls, wrapCaps, wrapResizes, fastWrapCaps, fastWrapResizes, loopStartWrapCaps, loopStartWrapResizes }));
})();
"""
        r = _run_node(script)
        self.assertIn(["live_loop", {"on": True, "rangeOnly": False}], r["fromSessionLoopCalls"])
        # Wrap with poll: both t1 (MIDI) & t2 (Audio) have pass 1 [1056000..1152000] + pass 2 [960000..1008000]
        self.assertEqual(len(r["wrapCaps"]), 4)
        t2_caps = [c for c in r["wrapCaps"] if c["track_id"] == "t2"]
        t1_caps = [c for c in r["wrapCaps"] if c["track_id"] == "t1"]
        self.assertEqual([c["at_sample"] for c in t2_caps], [1056000, 960000])
        self.assertEqual([c["at_sample"] for c in t1_caps], [1056000, 960000])
        self.assertIn({"regionId": "r1", "startSample": 1056000, "endSample": 1152000}, r["wrapResizes"])
        self.assertIn({"regionId": "r3", "startSample": 960000, "endSample": 1008000}, r["wrapResizes"])
        # Fast wrap before poll: pass 1 [1056000..1152000] + pass 2 [960000..984000] both kept
        self.assertEqual([c["at_sample"] for c in r["fastWrapCaps"]], [1056000, 960000])
        self.assertEqual(
            [(x["startSample"], x["endSample"]) for x in r["fastWrapResizes"]],
            [(1056000, 1152000), (960000, 984000)],
        )
        # Launch at loop.start + fast wrap before poll: pass 1 [960000..1152000] + pass 2 [960000..972000] both kept!
        self.assertEqual([c["at_sample"] for c in r["loopStartWrapCaps"]], [960000, 960000])
        self.assertEqual(
            [(x["startSample"], x["endSample"]) for x in r["loopStartWrapResizes"]],
            [(960000, 1152000), (960000, 972000)],
        )


    def test_pending_session_launch_past_song_end_keeps_rolling_before_cue_list_arrives(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  /* Stopped past song end (lengthBeats=64, playhead at 80), rec OFF, cue_list has NOT returned running yet */
  HX.S.session.lengthBeats = 64;
  HX.T.rec = false;
  HX.T.playing = false;
  HX.cues.apply({
    sample: 1920000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  });
  await HX.locate(80);
  calls.length = 0;
  nowMs = 1000;
  await HX.launch('t2', 0);
  /* Simulate next rAF frame (100ms later) BEFORE cue_list reports running */
  nowMs = 1100;
  const posFrame1 = HX.pos();
  const stateFrame1 = {
    playing: HX.T.playing,
    pos: posFrame1,
    len: HX.S.session.lengthBeats,
    viewLen: HX.S.ui.viewLengthBeats,
    stopCalls: calls.filter((c) => c[0] === 'transport_stop').length,
  };
  /* Also verify scene launch past song end with rec OFF */
  await HX.stop();
  await HX.locate(84);
  calls.length = 0;
  nowMs = 2000;
  await HX.launchScene(0);
  nowMs = 2200;
  const posScene = HX.pos();
  const stateScene = {
    playing: HX.T.playing,
    pos: posScene,
    stopCalls: calls.filter((c) => c[0] === 'transport_stop').length,
  };
  console.log(JSON.stringify({ stateFrame1, stateScene }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["stateFrame1"]["playing"])
        self.assertGreater(r["stateFrame1"]["pos"], 80)
        self.assertEqual(r["stateFrame1"]["len"], 64)
        self.assertNotIn("viewLen", r["stateFrame1"])
        self.assertEqual(r["stateFrame1"]["stopCalls"], 0)
        self.assertTrue(r["stateScene"]["playing"])
        self.assertGreater(r["stateScene"]["pos"], 84)
        self.assertEqual(r["stateScene"]["stopCalls"], 0)


    def test_mid_capture_bpm_and_meter_change_reloads_grid_and_snaps_to_new_bars(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
loadJs('js/timemap.js');
loadJs('js/tempogrid.js');
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  HX.mcp.tools.push('tempo_get_map', 'tempo_set_points', 'tempo_set_meter');
  let engineMap = {
    tempos: [{ beat: 0, bpm: 100, bpmEnd: 100, ramped: false }],
    meters: [{ bar: 1, divisionsPerBar: 4, noteValue: 4 }],
  };
  ctx._onMcp = (name, args) => {
    if (name === 'tempo_get_map') return JSON.parse(JSON.stringify(engineMap));
    if (name === 'tempo_set_points') {
      const pt = args.points && args.points[0];
      if (pt) engineMap.tempos = [{ beat: 0, bpm: pt.bpm, bpmEnd: pt.bpm, ramped: false }];
      return { ok: true };
    }
    if (name === 'tempo_set_meter') {
      engineMap.meters = [{ bar: args.bar || 1, divisionsPerBar: args.divisions_per_bar, noteValue: args.note_value }];
      return { ok: true };
    }
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 192000 };
    }
    return { resized: true };
  };
  HX.S.session.tempo = 100;
  await HX.grid.load();
  const gridBefore = HX.grid.get().bpmAt(25);

  /* Start rolling at bar 5 (100 BPM: 16 beats = 9.6s = 460800 samples) */
  HX.cues.apply({
    sample: 460800, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.8, beats: 8, followAction: 'again' },
      { slot: 1, name: 'Gtr 2', state: 'stopped', quantize: 'bar', lengthSeconds: 4.8, beats: 8, followAction: 'again' },
    ] }],
  });
  await HX.locate(16); /* 9.6s */
  HX.toggleRec();
  nowMs = 1000;
  await HX.launch('t2', 0);
  /* Advance 0.4s -> 10.0s (480000 samples) */
  nowMs = 1400;
  HX.cues.apply({
    sample: 480000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.8, beats: 8, positionFraction: 0.08, followAction: 'again' },
      { slot: 1, name: 'Gtr 2', state: 'stopped', quantize: 'bar', lengthSeconds: 4.8, beats: 8, followAction: 'again' },
    ] }],
  }, HX.cues._seq());

  /* Mid-capture BPM change 100 -> 150 via HX.tempo.setBpm(150)! */
  const secBefore = HX.beatsToSec(HX.pos());
  await HX.tempo.setBpm(150);
  const gridAfterBpm = HX.grid.get().bpmAt(25);
  const secAfter = HX.beatsToSec(HX.pos());

  /* At 150 BPM, 4/4 bar = 1.6s (76800 samples): bar 7 = 9.6s (460800), bar 8 = 11.2s (537600).
     Launch slot 1 at 10.1s (484800) -> MUST snap to bar 8 = 537600 (NOT stale 100-BPM 576000)! */
  nowMs = 1500; /* +0.1s -> 10.1s */
  await HX.launch('t2', 1);
  const queuedExpected = HX.cues.arrRec.queued.t2 && HX.cues.arrRec.queued.t2.expectedStartSample;
  /* Confirm slot 1 running at 11.3s (542400) */
  nowMs = 2700;
  HX.cues.apply({
    sample: 542400, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.8, beats: 8, followAction: 'again' },
      { slot: 1, name: 'Gtr 2', state: 'running', quantize: 'bar', lengthSeconds: 3.2, beats: 8, positionFraction: 0.03, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  nowMs = 3400; /* 12.0s = 576000 */
  HX.mcp.stop = async () => { calls.push(['transport_stop', {}]); return { sample: 576000, rolling: false }; };
  await HX.stop();
  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);

  /* Meter change via HX.tempo.setMeter('3/4') also reloads HX.grid immediately */
  await HX.tempo.setMeter('3/4', 1);
  const meterAfter = HX.grid.get().meterAtBar(1).divisionsPerBar;

  console.log(JSON.stringify({ gridBefore, gridAfterBpm, secBefore, secAfter, queuedExpected, captures, meterAfter }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["gridBefore"], 100)
        self.assertEqual(r["gridAfterBpm"], 150)
        self.assertAlmostEqual(r["secAfter"], r["secBefore"], places=2)
        self.assertEqual(r["queuedExpected"], 537600)
        self.assertEqual(r["captures"], [
            {"track_id": "t2", "slot": 0, "at_sample": 460800},
            {"track_id": "t2", "slot": 1, "at_sample": 537600},
        ])
        self.assertEqual(r["meterAfter"], 3)


    def test_launch_generation_ignores_stale_rolling_false_poll_during_from_stopped_launch(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  let nextReg = 1;
  let releaseScene = null;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'scene_launch') {
      return new Promise((res) => { releaseScene = () => res({ ok: true }); });
    }
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 192000 };
    }
    return { resized: true };
  };
  HX.cues.apply({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: -1, slots: [
        { slot: 0, name: 'Drums 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
        { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
      ] },
    ],
  });
  HX.T.playing = false; HX.T.stopBeat = 0; HX.cues.rolling = false;
  HX.toggleRec();
  nowMs = 1000;
  const preSeq = HX.cues._seq();
  const launchP = HX.launchScene(0);
  const midSeq = HX.cues._seq();

  /* Stale rolling:false poll arrives WHILE scene_launch RPC is still in flight (before ensureRolling runs!) */
  HX.cues.apply({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: -1, slots: [
        { slot: 0, name: 'Drums 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
        { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
      ] },
    ],
  }, midSeq);
  const duringRpc = {
    activeKeys: Object.keys(HX.cues.arrRec.active).sort(),
    closedCount: HX.cues.arrRec.closedIds.size,
  };

  /* Finish scene_launch -> ensureRolling() starts playback */
  releaseScene();
  await launchP;

  /* Another stale rolling:false poll whose request was issued BEFORE launch completed arrives right after */
  HX.cues.apply({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: -1, slots: [
        { slot: 0, name: 'Drums 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
        { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
      ] },
    ],
  }, preSeq);
  const afterStalePre = {
    playing: HX.T.playing,
    activeKeys: Object.keys(HX.cues.arrRec.active).sort(),
    closedCount: HX.cues.arrRec.closedIds.size,
  };

  /* Roll to beat 4 and stop -> BOTH tracks must be captured! */
  nowMs = 3000;
  HX.mcp.stop = async () => { calls.push(['transport_stop', {}]); return { sample: 96000, rolling: false }; };
  await HX.stop();
  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  console.log(JSON.stringify({ duringRpc, afterStalePre, captures }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["duringRpc"]["activeKeys"], ["t1", "t2"])
        self.assertEqual(r["duringRpc"]["closedCount"], 0)
        self.assertTrue(r["afterStalePre"]["playing"])
        self.assertEqual(r["afterStalePre"]["activeKeys"], ["t1", "t2"])
        self.assertEqual(r["afterStalePre"]["closedCount"], 0)
        self.assertEqual(len(r["captures"]), 2)


    def test_two_tabs_leader_election_prevents_duplicate_capture_follower_end_stop_and_syncs_bta(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const sharedLocal = new Map();
const sharedLocalStorage = {
  getItem: (k) => (sharedLocal.has(k) ? sharedLocal.get(k) : null),
  setItem: (k, v) => sharedLocal.set(k, String(v)),
  removeItem: (k) => sharedLocal.delete(k),
};
const channels = new Map();
class MockBroadcastChannel {
  constructor(name) {
    this.name = name;
    this.onmessage = null;
    if (!channels.has(name)) channels.set(name, new Set());
    channels.get(name).add(this);
  }
  postMessage(data) {
    const copy = JSON.parse(JSON.stringify(data));
    for (const ch of (channels.get(this.name) || [])) {
      if (ch !== this && typeof ch.onmessage === 'function') ch.onmessage({ data: copy });
    }
  }
  close() { const s = channels.get(this.name); if (s) s.delete(this); }
}

const allCalls = [];
let nextReg = 1;

function makeTab(name) {
  class ClassList {
    constructor() { this._s = new Set(); }
    add(...cs) { cs.filter(Boolean).forEach((c) => this._s.add(c)); }
    remove(...cs) { cs.forEach((c) => this._s.delete(c)); }
    toggle(c, f) { const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; }
    contains(c) { return this._s.has(c); }
  }
  class El {
    constructor(id) { this.id = id; this.attributes = {}; this.classList = new ClassList(); }
    setAttribute(k, v) { this.attributes[k] = String(v); }
    getAttribute(k) { return this.attributes[k] !== undefined ? this.attributes[k] : null; }
  }
  const els = { '#btnBackToArr': new El('btnBackToArr'), '#btnPlay': new El('btnPlay'), '#btnStop': new El('btnStop'), '#btnRec': new El('btnRec') };
  const evs = {};
  const winListeners = {};
  let nowMs = 1000;
  const tabCalls = [];
  const HX = {
    $: (s) => els[s] || null,
    $$: (s) => (els[s] ? [els[s]] : []),
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: () => {},
    toast: () => {},
    info: () => {},
    exportBusy: () => false,
    exportRefused: () => false,
    enginePid: 4242,
    engineSessionPath: '/tmp/DemoSong',
    refreshRegions: async () => {},
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: {
      connected: true,
      tools: ['cue_list', 'cue_launch', 'scene_launch', 'cue_stop', 'cue_capture_to_arrangement', 'region_resize_samples', 'track_get_regions', 'session_undo', 'session_redo', 'transport_play', 'transport_stop', 'transport_locate_sample'],
      has: (n) => HX.mcp.tools.includes(n),
      call: async (fn, args) => {
        tabCalls.push([fn, args || {}]);
        allCalls.push([name, fn, args || {}]);
        if (fn === 'cue_capture_to_arrangement') return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 192000 };
        return { resized: true };
      },
      play: async () => { tabCalls.push(['transport_play', {}]); allCalls.push([name, 'transport_play', {}]); return {}; },
      stop: async () => { tabCalls.push(['transport_stop', {}]); allCalls.push([name, 'transport_stop', {}]); return { sample: 1920000, rolling: false }; },
      locate: async (s) => { tabCalls.push(['transport_locate_sample', { sample: s }]); return {}; },
    },
  };
  const tabChannels = [];
  class TabBroadcastChannel extends MockBroadcastChannel {
    constructor(chName) { super(chName); tabChannels.push(this); }
  }
  const ctx = {
    window: null, HX, els, localStorage: sharedLocalStorage, BroadcastChannel: TabBroadcastChannel,
    addEventListener: (t, fn) => ((winListeners[t] = winListeners[t] || []).push(fn)),
    dispatchWin: (t) => (winListeners[t] || []).forEach((fn) => fn({})),
    closeTab: () => {
      (winListeners.beforeunload || []).forEach((fn) => fn({}));
      for (const ch of tabChannels) ch.close();
    },
    performance: { now: () => nowMs },
    setNow: (v) => { nowMs = v; },
    requestAnimationFrame: () => 1,
    setTimeout: () => 1, clearTimeout: () => {},
    setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.S.session = {
    name: 'Demo', path: '/tmp/DemoSong', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
    loop: { on: false, start: 0, end: 16 },
    tracks: [{ id: 't2', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
  };
  load('js/transport.js');
  load('js/cues.js');
  return { ctx, HX, els, tabCalls };
}

(async () => {
  const t1 = makeTab('tab1');
  const t2 = makeTab('tab2');
  const initialRoles = { t1: t1.HX.tabLeader && t1.HX.tabLeader.isLeader(), t2: t2.HX.tabLeader && t2.HX.tabLeader.isLeader() };

  const initCues = {
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  };
  t1.HX.cues.apply(initCues);
  t2.HX.cues.apply(initCues);

  /* (a) Idle follower tab2 rolling past song end MUST NOT call transport_stop! */
  t2.HX.T.playing = true; t2.HX.T.rec = false; t2.HX.T.anchorBeat = 70; t2.HX.T.anchorT = 1000;
  t2.ctx.setNow(1500);
  const t2PosPastEnd = t2.HX.pos();
  const t2StopsPastEnd = t2.tabCalls.filter((c) => c[0] === 'transport_stop').length;

  /* (b) Both tabs receive same cue_list polls while recording; ONLY leader tab1 captures regions (zero duplicates!) */
  t1.HX.locate(76); /* 1824000 */
  t1.HX.toggleRec();
  t2.HX.T.rec = true; /* even if follower thinks rec is on! */
  t1.ctx.setNow(2000);
  await t1.HX.launch('t2', 0);
  const runningCues = {
    sample: 1848000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.125, followAction: 'again' },
    ] }],
  };
  t1.HX.cues.apply(runningCues, t1.HX.cues._seq());
  t2.HX.cues.apply(runningCues, t2.HX.cues._seq());
  t1.ctx.setNow(4000);
  t2.ctx.setNow(4000);
  await t1.HX.stop();
  const stoppedCues = {
    sample: 1920000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  };
  t2.HX.cues.apply(stoppedCues, t2.HX.cues._seq());
  if (t2.HX.cues.arrRec.flushing) await t2.HX.cues.arrRec.flushing;
  const captureCalls = allCalls.filter((c) => c[1] === 'cue_capture_to_arrangement');

  /* (c) Back to Arrangement syncs across tabs without sessionStorage */
  await t1.HX.launch('t2', 0);
  await t1.HX.stopTrackClip('t2');
  const btaSyncedOnTab2 = t2.els['#btnBackToArr'].classList.contains('on');
  await t1.HX.backToArrangement();
  const btaClearedOnTab2 = !t2.els['#btnBackToArr'].classList.contains('on');

  /* (d) When tab1 closes (resigns), tab2 automatically takes over as leader */
  t1.ctx.dispatchWin('beforeunload');
  const afterResignRoles = { t1: t1.HX.tabLeader.isLeader(), t2: t2.HX.tabLeader.isLeader() };

  console.log(JSON.stringify({ initialRoles, t2PosPastEnd, t2StopsPastEnd, captureCalls, btaSyncedOnTab2, btaClearedOnTab2, afterResignRoles }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        self.assertEqual(r["initialRoles"], {"t1": True, "t2": False})
        self.assertGreater(r["t2PosPastEnd"], 70)
        self.assertEqual(r["t2StopsPastEnd"], 0)
        # Exactly 1 capture from tab1, 0 from follower tab2
        self.assertEqual(len(r["captureCalls"]), 1)
        self.assertEqual(r["captureCalls"][0][0], "tab1")
        self.assertTrue(r["btaSyncedOnTab2"])
        self.assertTrue(r["btaClearedOnTab2"])
        self.assertEqual(r["afterResignRoles"], {"t1": False, "t2": True})

    def test_back_to_arrangement_survives_reload_at_sample_zero_and_uses_no_session_storage(self):
        cues_src = (ROOT / "js" / "cues.js").read_text(encoding="utf-8")
        self.assertNotIn("sessionStorage", cues_src)
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const sharedLocal = new Map();
const sharedLocalStorage = {
  getItem: (k) => (sharedLocal.has(k) ? sharedLocal.get(k) : null),
  setItem: (k, v) => sharedLocal.set(k, String(v)),
  removeItem: (k) => sharedLocal.delete(k),
};

function bootTab(enginePid) {
  class ClassList {
    constructor() { this._s = new Set(); }
    add(...cs) { cs.filter(Boolean).forEach((c) => this._s.add(c)); }
    remove(...cs) { cs.forEach((c) => this._s.delete(c)); }
    toggle(c, f) { const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; }
    contains(c) { return this._s.has(c); }
  }
  class El {
    constructor(id) { this.id = id; this.attributes = {}; this.classList = new ClassList(); }
    setAttribute(k, v) { this.attributes[k] = String(v); }
    getAttribute(k) { return this.attributes[k] !== undefined ? this.attributes[k] : null; }
  }
  const els = { '#btnBackToArr': new El('btnBackToArr'), '#btnPlay': new El('btnPlay'), '#btnStop': new El('btnStop'), '#btnRec': new El('btnRec') };
  const evs = {};
  const HX = {
    $: (s) => els[s] || null, $$: (s) => (els[s] ? [els[s]] : []),
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: () => {}, toast: () => {}, info: () => {},
    exportBusy: () => false, exportRefused: () => false,
    enginePid,
    engineSessionPath: '/tmp/DemoSong',
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: {
      connected: true,
      tools: ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample'],
      has: (n) => HX.mcp.tools.includes(n),
      call: async () => ({}),
      play: async () => ({}),
      stop: async () => ({ sample: 0, rolling: false }),
      locate: async () => ({ sample: 0 }),
    },
  };
  const ctx = {
    window: null, HX, els, localStorage: sharedLocalStorage,
    performance: { now: () => 1000 },
    requestAnimationFrame: () => 1,
    setTimeout: () => 1, clearTimeout: () => {}, setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.S.session = {
    name: 'Demo', path: '/tmp/DemoSong', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
    loop: { on: false, start: 0, end: 16 },
    tracks: [{ id: 't2', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
  };
  load('js/transport.js');
  load('js/cues.js');
  return { HX, els };
}

(async () => {
  const stoppedAtZero = {
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  };
  const tabA = bootTab(7777);
  tabA.HX.cues.apply(stoppedAtZero);
  await tabA.HX.launch('t2', 0);
  await tabA.HX.stop();
  await tabA.HX.stop(); /* double-stop to sample 0 */
  const beforeReloadAtZero = tabA.els['#btnBackToArr'].classList.contains('on');

  /* Reload same engine pid at sample === 0, rolling === false -> MUST STAY ON! */
  const tabReloadSamePid = bootTab(7777);
  tabReloadSamePid.HX.cues.apply(stoppedAtZero);
  const afterReloadAtZero = tabReloadSamePid.els['#btnBackToArr'].classList.contains('on');

  /* Authoritative engine flag backToArrangement:false overrides any cached state even on same pid */
  tabReloadSamePid.HX.cues.apply(Object.assign({ backToArrangement: false }, stoppedAtZero));
  const afterEngineFalse = tabReloadSamePid.els['#btnBackToArr'].classList.contains('on');

  /* Fresh engine restart (new pid 8888) at sample === 0 -> starts clean OFF! */
  const tabNewPid = bootTab(8888);
  tabNewPid.HX.cues.apply(stoppedAtZero);
  const afterNewPid = tabNewPid.els['#btnBackToArr'].classList.contains('on');

  /* Authoritative engine per-track sessionOverride:true at sample === 0 -> lights ON! */
  tabNewPid.HX.cues.apply({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, sessionOverride: true, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar' },
    ] }],
  });
  const afterEngineTrackOverride = tabNewPid.els['#btnBackToArr'].classList.contains('on');

  console.log(JSON.stringify({ beforeReloadAtZero, afterReloadAtZero, afterEngineFalse, afterNewPid, afterEngineTrackOverride }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        self.assertTrue(r["beforeReloadAtZero"])
        self.assertTrue(r["afterReloadAtZero"])
        self.assertFalse(r["afterEngineFalse"])
        self.assertFalse(r["afterNewPid"])
        self.assertTrue(r["afterEngineTrackOverride"])


    def test_reload_mid_record_never_stops_rolling_engine_and_resumes_or_closes_persisted_take(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const sharedLocal = new Map();
const sharedLocalStorage = {
  getItem: (k) => (sharedLocal.has(k) ? sharedLocal.get(k) : null),
  setItem: (k, v) => sharedLocal.set(k, String(v)),
  removeItem: (k) => sharedLocal.delete(k),
};

let nextReg = 1;
function bootTab(enginePid) {
  class ClassList {
    constructor() { this._s = new Set(); }
    add(...cs) { cs.filter(Boolean).forEach((c) => this._s.add(c)); }
    remove(...cs) { cs.forEach((c) => this._s.delete(c)); }
    toggle(c, f) { const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; }
    contains(c) { return this._s.has(c); }
  }
  class El {
    constructor(id) { this.id = id; this.attributes = {}; this.classList = new ClassList(); }
    setAttribute(k, v) { this.attributes[k] = String(v); }
    getAttribute(k) { return this.attributes[k] !== undefined ? this.attributes[k] : null; }
  }
  const els = { '#btnBackToArr': new El('btnBackToArr'), '#btnPlay': new El('btnPlay'), '#btnStop': new El('btnStop'), '#btnRec': new El('btnRec') };
  const evs = {};
  const winListeners = {};
  const tabCalls = [];
  let nowMs = 1000;
  const HX = {
    $: (s) => els[s] || null, $$: (s) => (els[s] ? [els[s]] : []),
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: () => {}, toast: () => {}, info: () => {},
    exportBusy: () => false, exportRefused: () => false,
    enginePid,
    engineSessionPath: '/tmp/DemoSong',
    refreshRegions: async () => {},
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: {
      connected: true,
      tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_capture_to_arrangement', 'region_resize_samples', 'track_get_regions', 'session_undo', 'session_redo', 'transport_play', 'transport_stop', 'transport_locate_sample', 'transport_get_state'],
      has: (n) => HX.mcp.tools.includes(n),
      call: async (fn, args) => {
        tabCalls.push([fn, args || {}]);
        if (fn === 'cue_capture_to_arrangement') return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 384000 };
        return { resized: true };
      },
      play: async () => { tabCalls.push(['transport_play', {}]); return {}; },
      stop: async () => { tabCalls.push(['transport_stop', {}]); return { sample: 2160000, rolling: false }; },
      locate: async (s) => { tabCalls.push(['transport_locate_sample', { sample: s }]); return {}; },
    },
  };
  const ctx = {
    window: null, HX, els, localStorage: sharedLocalStorage,
    addEventListener: (t, fn) => ((winListeners[t] = winListeners[t] || []).push(fn)),
    dispatchWin: (t) => (winListeners[t] || []).forEach((fn) => fn({})),
    performance: { now: () => nowMs },
    setNow: (v) => { nowMs = v; },
    requestAnimationFrame: () => 1,
    setTimeout: () => 1, clearTimeout: () => {}, setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.S.session = {
    name: 'Demo', path: '/tmp/DemoSong', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
    loop: { on: false, start: 0, end: 16 },
    tracks: [{ id: 't2', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
  };
  load('js/transport.js');
  load('js/cues.js');
  return { ctx, HX, els, tabCalls };
}

(async () => {
  /* Path A: Start recording past song end (beat 80 = 1920000), reload while engine is STILL rolling at beat 86 (2064000) */
  const t1 = bootTab(5555);
  t1.HX.cues.apply({
    sample: 1920000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
    ] }],
  });
  await t1.HX.locate(80);
  t1.HX.toggleRec();
  await t1.HX.launch('t2', 0);
  t1.ctx.setNow(3000);
  t1.HX.cues.apply({
    sample: 2016000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.25, followAction: 'again' },
    ] }],
  }, t1.HX.cues._seq());
  /* Reload! */
  t1.ctx.dispatchWin('beforeunload');

  const t2 = bootTab(5555);
  /* Simulate meter-frame arriving on load BEFORE cue_list: engine already rolling at beat 86 > lengthBeats=64 */
  t2.HX.T.playing = true; t2.HX.T.anchorBeat = 86; t2.HX.T.anchorT = 1000;
  t2.ctx.setNow(1100);
  const posOnLoadBeforeCueList = t2.HX.pos();
  const stopOnLoadBeforeCueList = t2.tabCalls.filter((c) => c[0] === 'transport_stop').length;

  /* Now cue_list arrives showing t2:0 still running at 2064000 -> MUST resume with original launchSample 1920000! */
  t2.HX.cues.apply({
    sample: 2064000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.375, followAction: 'again' },
    ] }],
  }, t2.HX.cues._seq());
  const resumedState = {
    rec: t2.HX.T.rec,
    playing: t2.HX.T.playing,
    launchSample: t2.HX.cues.arrRec.active.t2 && t2.HX.cues.arrRec.active.t2.launchSample,
  };
  /* User stops at beat 90 (2160000) -> full take [1920000..2160000] captured! */
  t2.ctx.setNow(3000);
  await t2.HX.stop();
  const pathACaps = t2.tabCalls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const pathAResizes = t2.tabCalls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);

  /* Path B: Start recording, reload AFTER engine stopped at 2040000 (cannot resume) -> closes at 2040000 so take is kept! */
  t2.HX.T.rec = false;
  await t2.HX.locate(80);
  t2.HX.toggleRec();
  await t2.HX.launch('t2', 0);
  t2.HX.cues.apply({
    sample: 2016000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.25, followAction: 'again' },
    ] }],
  }, t2.HX.cues._seq());
  t2.ctx.dispatchWin('beforeunload');

  const t3 = bootTab(5555);
  t3.HX.cues.apply({
    sample: 2040000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
    ] }],
  }, t3.HX.cues._seq());
  if (t3.HX.cues.arrRec.flushing) await t3.HX.cues.arrRec.flushing;
  const pathBCaps = t3.tabCalls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const pathBResizes = t3.tabCalls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);

  /* Path C: New engine pid (9999) ignores stale records from pid 5555 */
  t3.HX.T.rec = false;
  await t3.HX.locate(80);
  t3.HX.toggleRec();
  await t3.HX.launch('t2', 0);
  t3.ctx.dispatchWin('beforeunload');
  const t4 = bootTab(9999);
  t4.HX.cues.apply({
    sample: 2040000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
    ] }],
  }, t4.HX.cues._seq());
  if (t4.HX.cues.arrRec.flushing) await t4.HX.cues.arrRec.flushing;
  const pathCCaps = t4.tabCalls.filter((c) => c[0] === 'cue_capture_to_arrangement').length;

  console.log(JSON.stringify({ posOnLoadBeforeCueList, stopOnLoadBeforeCueList, resumedState, pathACaps, pathAResizes, pathBCaps, pathBResizes, pathCCaps }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        self.assertGreater(r["posOnLoadBeforeCueList"], 86)
        self.assertEqual(r["stopOnLoadBeforeCueList"], 0)
        self.assertTrue(r["resumedState"]["rec"])
        self.assertTrue(r["resumedState"]["playing"])
        self.assertEqual(r["resumedState"]["launchSample"], 1920000)
        self.assertEqual(r["pathACaps"], [{"track_id": "t2", "slot": 0, "at_sample": 1920000}])
        self.assertEqual(r["pathAResizes"], [{"regionId": "r1", "startSample": 1920000, "endSample": 2160000}])
        self.assertEqual(r["pathBCaps"], [{"track_id": "t2", "slot": 0, "at_sample": 1920000}])
        self.assertEqual(r["pathBResizes"], [{"regionId": "r2", "startSample": 1920000, "endSample": 2040000}])
        self.assertEqual(r["pathCCaps"], 0)


    def test_launch_from_stopped_outside_loop_uses_engine_start_sample_not_preroll_playhead(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 384000 };
    }
    return { resized: true };
  };
  HX.cues.apply({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
    ] }],
  });

  /* (1) Stopped BEFORE loop [40..48] (at beat 0 = 0 samples), Loop ON, Rec ON */
  HX.S.session.loop = { on: true, start: 40, end: 48 }; /* 960000 .. 1152000 */
  HX.liveEngine.loop = async (on) => {
    calls.push(['live_loop', { on: !!on }]);
    return { transport: { rolling: true, sample: 960000 } };
  };
  await HX.locate(0);
  HX.toggleRec();
  nowMs = 1000;
  await HX.launch('t2', 0);
  const launchSampleBefore = HX.cues.arrRec.active.t2 && HX.cues.arrRec.active.t2.launchSample;
  nowMs = 2000; /* +1s -> beat 42 = 1008000 */
  HX.cues.apply({
    sample: 1008000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.125, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  HX.mcp.stop = async () => { calls.push(['transport_stop', {}]); return { sample: 1008000, rolling: false }; };
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  const capsBeforeLoop = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const resizesBeforeLoop = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);

  /* (2) Stopped AFTER loop.end (at beat 60 = 1440000), Loop ON, Rec ON, launchScene(0) */
  calls.length = 0;
  await HX.locate(60);
  nowMs = 3000;
  await HX.launchScene(0);
  const launchSampleAfter = HX.cues.arrRec.active.t2 && HX.cues.arrRec.active.t2.launchSample;
  nowMs = 4000;
  HX.cues.apply({
    sample: 1008000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.125, followAction: 'again' },
    ] }],
  }, HX.cues._seq());
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  const capsAfterLoop = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);

  /* (3) Loop OFF, stopped at beat 0, engine transport_play reports actual start at sample 96000 (beat 4) */
  calls.length = 0;
  HX.S.session.loop.on = false;
  HX.mcp.play = async () => { calls.push(['transport_play', {}]); return { sample: 96000, rolling: true }; };
  await HX.locate(0);
  nowMs = 5000;
  await HX.launch('t2', 0);
  const launchSampleFromPlayRes = HX.cues.arrRec.active.t2 && HX.cues.arrRec.active.t2.launchSample;
  HX.mcp.stop = async () => { calls.push(['transport_stop', {}]); return { sample: 144000, rolling: false }; };
  nowMs = 6000;
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  const capsFromPlayRes = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);

  console.log(JSON.stringify({
    launchSampleBefore, capsBeforeLoop, resizesBeforeLoop,
    launchSampleAfter, capsAfterLoop,
    launchSampleFromPlayRes, capsFromPlayRes,
  }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["launchSampleBefore"], 960000)
        self.assertEqual(r["capsBeforeLoop"], [{"track_id": "t2", "slot": 0, "at_sample": 960000}])
        self.assertEqual(r["resizesBeforeLoop"], [{"regionId": "r1", "startSample": 960000, "endSample": 1008000}])
        self.assertEqual(r["launchSampleAfter"], 960000)
        self.assertEqual(r["capsAfterLoop"], [{"track_id": "t2", "slot": 0, "at_sample": 960000}])
        self.assertEqual(r["launchSampleFromPlayRes"], 96000)
        self.assertEqual(r["capsFromPlayRes"], [{"track_id": "t2", "slot": 0, "at_sample": 96000}])


    def test_queued_launch_wraps_expected_start_to_loop_start_and_resolves_unknown_midi_length(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
loadJs('js/timemap.js');
loadJs('js/tempogrid.js');
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 192000 };
    }
    return { resized: true };
  };
  /* 1-bar loop [56..60] = 1344000..1440000 at 120 BPM / 48 kHz */
  HX.S.session.loop = { on: true, start: 56, end: 60 };
  HX.cues.apply({
    sample: 1380000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      /* MIDI slot has NO lengthSeconds, NO lengthSamples, NO beats, and an orphaned trigger regionId (exact engine 0.5.0 shape!) */
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: -1, slots: [
        { slot: 0, name: 'Drums (Live clip 3)', regionId: 'cloned-trigger-99', state: 'stopped', quantize: 'bar', followAction: 'again' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
        { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
      ] },
    ],
  });
  HX.T.playing = true; HX.T.anchorBeat = 57.5; HX.T.anchorT = 1000;
  nowMs = 1000;
  HX.toggleRec();
  /* Launch Scene 0 mid-bar -> both queued with expectedStartSample = 1440000 (= loop.end) */
  await HX.launchScene(0);
  const queuedBeforeWrap = {
    t1: HX.cues.arrRec.queued.t1 && HX.cues.arrRec.queued.t1.expectedStartSample,
    t2: HX.cues.arrRec.queued.t2 && HX.cues.arrRec.queued.t2.expectedStartSample,
  };
  /* Poll before wrap sets lastPollSample = 1428000 (beat 59.5) */
  HX.cues.apply({
    sample: 1428000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: 0, slots: [
        { slot: 0, name: 'Drums (Live clip 3)', regionId: 'cloned-trigger-99', state: 'waiting_to_start', quantize: 'bar', positionFraction: 0, followAction: 'again' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
        { slot: 0, name: 'Gtr 1', state: 'waiting_to_start', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0, followAction: 'again' },
      ] },
    ],
  }, HX.cues._seq());
  /* Transport wraps past 1440000 -> 1344000 and enters running at 1368000 (beat 57) */
  nowMs = 2250;
  HX.T.anchorBeat = 57; HX.T.anchorT = 2250;
  HX.cues.apply({
    sample: 1368000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: 0, slots: [
        { slot: 0, name: 'Drums (Live clip 3)', regionId: 'cloned-trigger-99', state: 'running', quantize: 'bar', positionFraction: 0.125, followAction: 'again' },
      ] },
      { trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
        { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.125, followAction: 'again' },
      ] },
    ],
  }, HX.cues._seq());
  const activeAfterWrap = {
    t1: HX.cues.arrRec.active.t1 && HX.cues.arrRec.active.t1.launchSample,
    t2: HX.cues.arrRec.active.t2 && HX.cues.arrRec.active.t2.launchSample,
  };
  /* Toggle Loop OFF mid-pass, then Stop at beat 58 (1392000 < 1440000) -> MUST keep BOTH MIDI t1 and Audio t2! */
  HX.toggleLoop();
  nowMs = 2750;
  HX.mcp.stop = async () => { calls.push(['transport_stop', {}]); return { sample: 1392000, rolling: false }; };
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const resizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);

  /* Also verify source-region name fallback in store + lengthBeats fallback through tempo map */
  HX.S.session.tracks[0].clips.push({ id: 'orig-midi-clip', name: 'Drums (Live clip 3)', kind: 'midi', start: 0, len: 8, lenS: 192000 });
  HX.T.playing = false; HX.T.stopBeat = 0; HX.S.session.loop.on = false;
  HX.cues.apply({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: -1, slots: [
        { slot: 0, name: 'Drums (Live clip 3)', regionId: 'cloned-trigger-99', state: 'stopped', quantize: 'bar', followAction: 'again' },
        { slot: 1, name: 'Unmatched MIDI', regionId: 'cloned-other', state: 'stopped', quantize: 'bar', lengthBeats: 6, followAction: 'again' },
      ] },
    ],
  });
  await HX.launch('t1', 0);
  const resolvedFromStoreLen = HX.cues.arrRec.active.t1 && HX.cues.arrRec.active.t1.clipLenSamples;
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off
  await HX.locate(0);
  await HX.launch('t1', 1);
  const resolvedFromLengthBeats = HX.cues.arrRec.active.t1 && HX.cues.arrRec.active.t1.clipLenSamples;
  await HX.stop();
  if (!HX.T.rec) HX.toggleRec();      // Stop switched Record off

  console.log(JSON.stringify({ queuedBeforeWrap, activeAfterWrap, captures, resizes, resolvedFromStoreLen, resolvedFromLengthBeats }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["queuedBeforeWrap"], {"t1": 1440000, "t2": 1440000})
        self.assertEqual(r["activeAfterWrap"], {"t1": 1344000, "t2": 1344000})
        t1_caps = [c for c in r["captures"] if c["track_id"] == "t1"]
        t2_caps = [c for c in r["captures"] if c["track_id"] == "t2"]
        self.assertEqual(t1_caps, [{"track_id": "t1", "slot": 0, "at_sample": 1344000}])
        self.assertEqual(t2_caps, [{"track_id": "t2", "slot": 0, "at_sample": 1344000}])
        self.assertEqual(r["resolvedFromStoreLen"], 192000)
        self.assertEqual(r["resolvedFromLengthBeats"], 144000)


    def test_leader_failover_on_close_and_5s_heartbeat_starvation_preserves_recording(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const sharedLocal = new Map();
const sharedLocalStorage = {
  getItem: (k) => (sharedLocal.has(k) ? sharedLocal.get(k) : null),
  setItem: (k, v) => sharedLocal.set(k, String(v)),
  removeItem: (k) => sharedLocal.delete(k),
};
const channels = new Map();
class MockBroadcastChannel {
  constructor(name) {
    this.name = name;
    this.onmessage = null;
    if (!channels.has(name)) channels.set(name, new Set());
    channels.get(name).add(this);
  }
  postMessage(data) {
    const copy = JSON.parse(JSON.stringify(data));
    for (const ch of (channels.get(this.name) || [])) {
      if (ch !== this && typeof ch.onmessage === 'function') ch.onmessage({ data: copy });
    }
  }
  close() { const s = channels.get(this.name); if (s) s.delete(this); }
}

let nextReg = 1;
const allCaptures = [];

function makeTab(name, view) {
  class ClassList {
    constructor() { this._s = new Set(); }
    add(...cs) { cs.filter(Boolean).forEach((c) => this._s.add(c)); }
    remove(...cs) { cs.forEach((c) => this._s.delete(c)); }
    toggle(c, f) { const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; }
    contains(c) { return this._s.has(c); }
  }
  class El {
    constructor(id) { this.id = id; this.attributes = {}; this.classList = new ClassList(); }
    setAttribute(k, v) { this.attributes[k] = String(v); }
    getAttribute(k) { return this.attributes[k] !== undefined ? this.attributes[k] : null; }
  }
  const els = { '#btnBackToArr': new El('btnBackToArr'), '#btnPlay': new El('btnPlay'), '#btnStop': new El('btnStop'), '#btnRec': new El('btnRec') };
  const evs = {};
  const winListeners = {};
  const scheduledTimeouts = [];
  let nowMs = 1000;
  let fakeEpoch = Date.now();
  const HX = {
    $: (s) => els[s] || null, $$: (s) => (els[s] ? [els[s]] : []),
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: () => {}, toast: () => {}, info: () => {},
    exportBusy: () => false, exportRefused: () => false,
    enginePid: 7070,
    engineSessionPath: '/tmp/FailoverSong',
    refreshRegions: async () => {},
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: {
      connected: true,
      tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_capture_to_arrangement', 'region_resize_samples', 'track_get_regions', 'session_undo', 'session_redo', 'transport_play', 'transport_stop', 'transport_locate_sample'],
      has: (n) => HX.mcp.tools.includes(n),
      call: async (fn, args) => {
        if (fn === 'cue_capture_to_arrangement') {
          allCaptures.push([name, args]);
          return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 384000 };
        }
        return { resized: true };
      },
      play: async () => ({}),
      stop: async () => ({ sample: 2160000, rolling: false }),
      locate: async () => ({}),
    },
  };
  const FakeDate = function (...a) { return a.length ? new Date(...a) : new Date(fakeEpoch); };
  FakeDate.now = () => fakeEpoch;
  const tabChannels = [];
  class TabBroadcastChannel extends MockBroadcastChannel {
    constructor(chName) { super(chName); tabChannels.push(this); }
  }
  const ctx = {
    window: null, HX, els, localStorage: sharedLocalStorage, BroadcastChannel: TabBroadcastChannel,
    addEventListener: (t, fn) => ((winListeners[t] = winListeners[t] || []).push(fn)),
    dispatchWin: (t) => (winListeners[t] || []).forEach((fn) => fn({})),
    closeTab: () => {
      (winListeners.beforeunload || []).forEach((fn) => fn({}));
      for (const ch of tabChannels) ch.close();
    },
    performance: { now: () => nowMs },
    setNow: (v) => { nowMs = v; },
    advanceEpoch: (ms) => { fakeEpoch += ms; },
    scheduledTimeouts,
    requestAnimationFrame: () => 1,
    setTimeout: (fn, ms) => { scheduledTimeouts.push({ fn, ms }); return scheduledTimeouts.length; },
    clearTimeout: () => {},
    setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date: FakeDate, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.S.ui.view = view || 'session';
  HX.S.session = {
    name: 'FailoverSong', path: '/tmp/FailoverSong', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
    loop: { on: false, start: 0, end: 16 },
    tracks: [{ id: 't2', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
  };
  load('js/transport.js');
  load('js/cues.js');
  return { ctx, HX, els, scheduledTimeouts };
}

const initCues = () => ({
  sample: 1920000, sampleRate: 48000, rolling: false, scenes: 8,
  tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
    { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
  ] }],
});
const runningCues = () => ({
  sample: 2016000, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
    { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.25, followAction: 'again' },
  ] }],
});

(async () => {
  /* Scenario A: Leader tab1 records mid-take and closes; follower tab2 (in Arrange view) takes over and captures take! */
  const t1 = makeTab('tab1', 'session');
  const t2 = makeTab('tab2', 'arrange');
  t1.HX.cues.apply(initCues());
  t2.HX.cues.apply(initCues());
  await t1.HX.locate(80);
  t1.HX.toggleRec();
  await t1.HX.launch('t2', 0);
  t1.HX.cues.apply(runningCues(), t1.HX.cues._seq());
  t2.scheduledTimeouts.length = 0;
  /* tab1 closes mid-record! */
  t1.ctx.closeTab();
  const t2KickedOnFailover = t2.scheduledTimeouts.length > 0;
  /* tab2 polls cue_list and then user hits Stop in tab2 */
  t2.HX.cues.apply(runningCues(), t2.HX.cues._seq());
  const scenAState = { isLeader: t2.HX.tabLeader.isLeader(), rec: t2.HX.T.rec, launchSample: t2.HX.cues.arrRec.active.t2 && t2.HX.cues.arrRec.active.t2.launchSample };
  await t2.HX.stop();
  const scenACaps = allCaptures.splice(0, allCaptures.length);

  /* Scenario B: tab2 was PREVIOUSLY leader (hydratedArrRec=true), tab3 steals leadership, records, then closes;
     tab2 regains leadership and MUST re-hydrate persisted take! */
  const t3 = makeTab('tab3', 'session');
  t3.HX.cues.apply(initCues());
  t2.HX.T.rec = false;
  await t3.HX.locate(80);
  t3.HX.toggleRec(); /* steals leadership from t2 */
  await t3.HX.launch('t2', 0);
  t3.HX.cues.apply(runningCues(), t3.HX.cues._seq());
  t3.ctx.closeTab();
  t2.HX.cues.apply(runningCues(), t2.HX.cues._seq());
  const scenBState = { isLeader: t2.HX.tabLeader.isLeader(), rec: t2.HX.T.rec, launchSample: t2.HX.cues.arrRec.active.t2 && t2.HX.cues.arrRec.active.t2.launchSample };
  await t2.HX.stop();
  const scenBCaps = allCaptures.splice(0, allCaptures.length);

  /* Scenario C: Leader heartbeat starved for 5s mid-record -> follower t4 steals leadership, t2 persists before demotion,
     t4 hydrates and captures take on Stop (ZERO lost takes, ZERO duplicates)! */
  const t4 = makeTab('tab4', 'arrange');
  t4.HX.cues.apply(initCues());
  t2.HX.T.rec = false;
  await t2.HX.locate(80);
  t2.HX.toggleRec();
  await t2.HX.launch('t2', 0);
  t2.HX.cues.apply(runningCues(), t2.HX.cues._seq());
  /* Starve t2's heartbeat for 5000ms (> 3500ms TTL) and run t4's heartbeat */
  t4.ctx.advanceEpoch(5000);
  t4.HX.tabLeader._heartbeat();
  t4.HX.cues.apply(runningCues(), t4.HX.cues._seq());
  const scenCState = {
    t2Leader: t2.HX.tabLeader.isLeader(),
    t4Leader: t4.HX.tabLeader.isLeader(),
    t4Rec: t4.HX.T.rec,
    t4LaunchSample: t4.HX.cues.arrRec.active.t2 && t4.HX.cues.arrRec.active.t2.launchSample,
  };
  await t4.HX.stop();
  const scenCCaps = allCaptures.splice(0, allCaptures.length);

  /* Scenario D: Instant Stop in new leader BEFORE cue_list poll runs still hydrates and captures take */
  t2.HX.T.rec = false;
  t4.HX.T.rec = false;
  await t4.HX.locate(80);
  t4.HX.toggleRec();
  await t4.HX.launch('t2', 0);
  t4.HX.cues.apply(runningCues(), t4.HX.cues._seq());
  t4.ctx.closeTab();
  /* t2 is now leader, user clicks Stop IMMEDIATELY without waiting for cue_list poll */
  await t2.HX.stop();
  const scenDCaps = allCaptures.splice(0, allCaptures.length);

  console.log(JSON.stringify({ t2KickedOnFailover, scenAState, scenACaps, scenBState, scenBCaps, scenCState, scenCCaps, scenDCaps }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        # Scenario A
        self.assertTrue(r["t2KickedOnFailover"])
        self.assertEqual(r["scenAState"], {"isLeader": True, "rec": True, "launchSample": 1920000})
        self.assertEqual(r["scenACaps"], [["tab2", {"track_id": "t2", "slot": 0, "at_sample": 1920000}]])
        # Scenario B
        self.assertEqual(r["scenBState"], {"isLeader": True, "rec": True, "launchSample": 1920000})
        self.assertEqual(r["scenBCaps"], [["tab2", {"track_id": "t2", "slot": 0, "at_sample": 1920000}]])
        # Scenario C (5s heartbeat starvation)
        self.assertFalse(r["scenCState"]["t2Leader"])
        self.assertTrue(r["scenCState"]["t4Leader"])
        self.assertTrue(r["scenCState"]["t4Rec"])
        self.assertEqual(r["scenCState"]["t4LaunchSample"], 1920000)
        self.assertEqual(r["scenCCaps"], [["tab4", {"track_id": "t2", "slot": 0, "at_sample": 1920000}]])
        # Scenario D (instant Stop right after failover before next cue_list poll)
        self.assertEqual(r["scenDCaps"], [["tab2", {"track_id": "t2", "slot": 0, "at_sample": 1920000}]])

    def test_quota_exceeded_or_unwritable_local_storage_keeps_single_tab_as_leader_and_uses_broadcast_channel(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const channels = new Map();
class MockBroadcastChannel {
  constructor(name) {
    this.name = name;
    this.onmessage = null;
    if (!channels.has(name)) channels.set(name, new Set());
    channels.get(name).add(this);
  }
  postMessage(data) {
    const copy = JSON.parse(JSON.stringify(data));
    for (const ch of (channels.get(this.name) || [])) {
      if (ch !== this && typeof ch.onmessage === 'function') ch.onmessage({ data: copy });
    }
  }
  close() { const s = channels.get(this.name); if (s) s.delete(this); }
}

function makeTab(name, opts) {
  const evs = {};
  const winListeners = {};
  const tabChannels = [];
  const captures = [];
  let stopCalls = 0;
  let nowMs = 1000;
  class TabBC extends MockBroadcastChannel {
    constructor(n) { super(n); tabChannels.push(this); }
  }
  const HX = {
    $: () => null, $$: () => [],
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: () => {}, toast: () => {}, info: () => {},
    exportBusy: () => false, exportRefused: () => false,
    enginePid: 8080, engineSessionPath: '/tmp/QuotaSong',
    refreshRegions: async () => {},
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: {
      connected: true,
      tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_capture_to_arrangement', 'region_resize_samples', 'track_get_regions', 'transport_play', 'transport_stop', 'transport_locate_sample'],
      has: (n) => HX.mcp.tools.includes(n),
      call: async (fn, args) => {
        if (fn === 'cue_capture_to_arrangement') {
          captures.push(args);
          return { trackId: args.track_id, slot: args.slot, regionId: 'r1', startSample: args.at_sample, lengthSamples: 384000 };
        }
        return { resized: true };
      },
      play: async () => ({}),
      stop: async () => { stopCalls++; return { sample: 2160000, rolling: false }; },
      locate: async () => ({}),
    },
  };
  const ctx = {
    window: null, HX,
    localStorage: opts.localStorage,
    BroadcastChannel: opts.useBC ? TabBC : undefined,
    addEventListener: (t, fn) => ((winListeners[t] = winListeners[t] || []).push(fn)),
    closeTab: () => {
      (winListeners.beforeunload || []).forEach((fn) => fn({}));
      for (const ch of tabChannels) ch.close();
    },
    performance: { now: () => nowMs },
    setNow: (v) => { nowMs = v; },
    requestAnimationFrame: () => 1,
    setTimeout: () => 1, clearTimeout: () => {},
    setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'QuotaSong', path: '/tmp/QuotaSong', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
    loop: { on: false, start: 0, end: 16 },
    tracks: [{ id: 't2', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
  };
  load('js/transport.js');
  load('js/cues.js');
  return { ctx, HX, captures, getStopCalls: () => stopCalls };
}

const quotaLS = {
  getItem: () => null,
  setItem: () => { const e = new Error('QuotaExceededError'); e.name = 'QuotaExceededError'; throw e; },
  removeItem: () => { const e = new Error('QuotaExceededError'); e.name = 'QuotaExceededError'; throw e; },
};
const securityLS = {
  getItem: () => { throw new Error('SecurityError'); },
  setItem: () => { throw new Error('SecurityError'); },
  removeItem: () => { throw new Error('SecurityError'); },
};

const initCues = () => ({
  sample: 1920000, sampleRate: 48000, rolling: false, scenes: 8,
  tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
    { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
  ] }],
});
const runningCues = () => ({
  sample: 2016000, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
    { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.25, followAction: 'again' },
  ] }],
});

(async () => {
  /* Case A: Single tab with QuotaExceededError stays leader, records clip, and stops at plain song end */
  const a = makeTab('A', { localStorage: quotaLS, useBC: false });
  const aInitLeader = a.HX.tabLeader.isLeader();
  a.HX.tabLeader._heartbeat();
  const aAfterHbLeader = a.HX.tabLeader.isLeader();
  a.HX.cues.apply(initCues());
  await a.HX.locate(80);
  a.HX.toggleRec();
  await a.HX.launch('t2', 0);
  a.ctx.setNow(3000);
  a.HX.cues.apply(runningCues(), a.HX.cues._seq());
  await a.HX.stop();
  const aCaptures = a.captures.slice();
  /* Plain Arrangement stop at song end works */
  a.HX.T.rec = false;
  a.HX.cues.apply({ sample: 0, sampleRate: 48000, rolling: false, scenes: 8, tracks: [{ trackId: 't2', playingSlot: -1, slots: [] }] });
  const endLen = a.HX.S.session.lengthBeats;
  a.HX.T.playing = true; a.HX.T.anchorBeat = endLen - 4; a.HX.T.anchorT = 3000;
  a.ctx.setNow(6000); /* +6 beats -> endLen + 2 >= endLen */
  const aEndPos = a.HX.pos();
  const aEndStopped = !a.HX.T.playing;

  /* Case B: Two tabs with QuotaExceededError coordinate via BroadcastChannel */
  const b1 = makeTab('B1', { localStorage: quotaLS, useBC: true });
  const b2 = makeTab('B2', { localStorage: quotaLS, useBC: true });
  const bAfterBoot = { b1: b1.HX.tabLeader.isLeader(), b2: b2.HX.tabLeader.isLeader() };
  b1.HX.tabLeader.claim(true);
  const bAfterB1Claim = { b1: b1.HX.tabLeader.isLeader(), b2: b2.HX.tabLeader.isLeader() };
  b1.ctx.closeTab();
  const bAfterB1Close = { b2: b2.HX.tabLeader.isLeader() };
  b2.ctx.closeTab();

  /* Case C: SecurityError on all localStorage methods, no BroadcastChannel */
  const c = makeTab('C', { localStorage: securityLS, useBC: false });
  const cLeader = c.HX.tabLeader.isLeader();
  c.HX.tabLeader._heartbeat();
  const cLeaderAfterHb = c.HX.tabLeader.isLeader();

  console.log(JSON.stringify({ aInitLeader, aAfterHbLeader, aCaptures, endLen, aEndPos, aEndStopped, bAfterBoot, bAfterB1Claim, bAfterB1Close, cLeader, cLeaderAfterHb }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        # Case A
        self.assertTrue(r["aInitLeader"])
        self.assertTrue(r["aAfterHbLeader"])
        self.assertEqual(r["aCaptures"], [{"track_id": "t2", "slot": 0, "at_sample": 1920000}])
        self.assertEqual(r["aEndPos"], r["endLen"])
        self.assertTrue(r["aEndStopped"])
        # Case B: BroadcastChannel coordinates leadership with exactly one leader
        self.assertNotEqual(r["bAfterBoot"]["b1"], r["bAfterBoot"]["b2"])
        self.assertEqual(r["bAfterB1Claim"], {"b1": True, "b2": False})
        self.assertEqual(r["bAfterB1Close"], {"b2": True})
        # Case C: SecurityError single-tab fallback
        self.assertTrue(r["cLeader"])
        self.assertTrue(r["cLeaderAfterHb"])

    def test_persisted_arrrec_enforces_12h_ttl_position_guard_and_prunes_stale_keys(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

function makeEnv(initialEntries, nowEpoch) {
  const store = new Map(Object.entries(initialEntries || {}));
  const localStorage = {
    get length() { return store.size; },
    key: (i) => Array.from(store.keys())[i] || null,
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
  const evs = {};
  const logs = [];
  const captures = [];
  const FakeDate = function (...a) { return a.length ? new Date(...a) : new Date(nowEpoch); };
  FakeDate.now = () => nowEpoch;
  const HX = {
    $: () => null, $$: () => [],
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: (lvl, msg) => logs.push([lvl, msg]),
    toast: () => {}, info: () => {},
    exportBusy: () => false, exportRefused: () => false,
    enginePid: 7070, engineSessionPath: '/tmp/TtlSong',
    refreshRegions: async () => {},
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: {
      connected: true,
      tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_capture_to_arrangement', 'region_resize_samples', 'track_get_regions', 'transport_play', 'transport_stop', 'transport_locate_sample'],
      has: (n) => HX.mcp.tools.includes(n),
      call: async (fn, args) => {
        if (fn === 'cue_capture_to_arrangement') {
          captures.push(args);
          return { trackId: args.track_id, slot: args.slot, regionId: 'r1', startSample: args.at_sample, lengthSamples: 384000 };
        }
        return { resized: true };
      },
      play: async () => ({}),
      stop: async () => ({}),
      locate: async () => ({}),
    },
  };
  const ctx = {
    window: null, HX, localStorage,
    addEventListener: () => {},
    performance: { now: () => 1000 },
    requestAnimationFrame: () => 1,
    setTimeout: () => 1, clearTimeout: () => {},
    setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date: FakeDate, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.log = (lvl, msg) => logs.push([lvl, msg]);
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'TtlSong', path: '/tmp/TtlSong', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
    loop: { on: false, start: 0, end: 16 },
    tracks: [{ id: 't2', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
  };
  load('js/transport.js');
  load('js/cues.js');
  return { HX, store, logs, captures };
}

const NOW = 1770000000000;
const KEY = 'hx_sv_arrrec_v1:/tmp/TtlSong:7070';
const makePayload = (savedAt, extra) => JSON.stringify(Object.assign({
  version: 1,
  savedAt,
  sessionPath: '/tmp/TtlSong',
  enginePid: '7070',
  recEnabled: true,
  active: {
    t2: { id: 'tab-x:1', trackId: 't2', slot: 0, launchSample: 1920000, clipLenSamples: 384000, looping: true, name: 'Gtr 1', closed: false, lastFrac: 0.25 },
  },
  completed: [],
  stoppingAt: {},
  lastPollSample: 2016000,
}, extra || {}));

const stoppedAfter = {
  sample: 2040000, sampleRate: 48000, rolling: false, scenes: 8,
  tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
    { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
  ] }],
};
const stoppedRewound = {
  sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
  tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
    { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'again' },
  ] }],
};

(async () => {
  /* Case A: savedAt > 12h old -> discarded (log line, no region, key removed) */
  const a = makeEnv({ [KEY]: makePayload(NOW - 13 * 3600 * 1000) }, NOW);
  a.HX.cues.apply(stoppedAfter);
  await new Promise((r) => setTimeout(r, 20));

  /* Case B: savedAt < 12h, but engine stopped/rewound BEFORE launchSample (0 < 1920000) -> discarded */
  const b = makeEnv({ [KEY]: makePayload(NOW - 60 * 1000) }, NOW);
  b.HX.cues.apply(stoppedRewound);
  await new Promise((r) => setTimeout(r, 20));

  /* Case C: savedAt 11h old, same session & pid, engine stopped AFTER launchSample -> kept and flushed! */
  const c = makeEnv({ [KEY]: makePayload(NOW - 11 * 3600 * 1000) }, NOW);
  c.HX.cues.apply(stoppedAfter);
  await new Promise((r) => setTimeout(r, 20));

  /* Case D: Stale keys from other PIDs and other sessions pruned on load, while current keys & unrelated keys stay */
  const d = makeEnv({
    'hx_sv_arrrec_v1:/tmp/OtherSong:7070': makePayload(NOW - 1000),
    'hx_sv_arrrec_v1:/tmp/TtlSong:9999': makePayload(NOW - 1000),
    'hx_sv_bta_v1:/tmp/OtherSong:7070': '["t2"]',
    'hx_sv_bta_v1:/tmp/TtlSong:9999': '["t2"]',
    'hx_sv_bta_v1:/tmp/TtlSong:7070': '["t2"]',
    'hx_user_pref': 'keep-me',
  }, NOW);
  d.HX.cues.apply(stoppedAfter);
  await new Promise((r) => setTimeout(r, 20));

  /* Case E: Unconnected Demo boot (loadMock emits 'session' with enginePid=undefined) MUST NOT prune live persisted records! */
  const e = makeEnv({
    [KEY]: makePayload(NOW - 1000),
    'hx_sv_bta_v1:/tmp/TtlSong:7070': '["t2"]',
    'hx_sv_arrrec_v1:/tmp/OtherSong:9999': makePayload(NOW - 1000),
  }, NOW);
  e.HX.mcp.connected = false;
  e.HX.enginePid = undefined;
  e.HX.engineSessionPath = undefined;
  e.HX.S.session = { name: 'Demo', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64, loop: { on: false, start: 0, end: 16 }, tracks: [], returns: [], master: { id: 'M', isMaster: true } };
  e.HX.emit('session');
  const eKeySurvivedDemoBoot = e.store.has(KEY);
  /* Once connected with real enginePid & sessionPath, active key survives and stale other-pid key is pruned */
  e.HX.mcp.connected = true;
  e.HX.enginePid = 7070;
  e.HX.engineSessionPath = '/tmp/TtlSong';
  e.HX.S.session.path = '/tmp/TtlSong';
  e.HX.cues.apply(stoppedAfter);
  await new Promise((r) => setTimeout(r, 20));

  console.log(JSON.stringify({
    aCaps: a.captures, aKeyLeft: a.store.has(KEY), aLogs: a.logs,
    bCaps: b.captures, bKeyLeft: b.store.has(KEY), bLogs: b.logs,
    cCaps: c.captures,
    dKeys: Array.from(d.store.keys()).sort(),
    eKeySurvivedDemoBoot,
    eCaps: e.captures,
    eKeys: Array.from(e.store.keys()).sort(),
  }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        # Case A: >12h expired -> discarded with log line, 0 regions
        self.assertEqual(r["aCaps"], [])
        self.assertFalse(r["aKeyLeft"])
        self.assertTrue(len(r["aLogs"]) >= 1)
        # Case B: engine rewound before launchSample -> discarded with log line, 0 regions
        self.assertEqual(r["bCaps"], [])
        self.assertFalse(r["bKeyLeft"])
        self.assertTrue(len(r["bLogs"]) >= 1)
        # Case C: 11h old + stopped after launchSample -> resumed & flushed
        self.assertEqual(r["cCaps"], [{"track_id": "t2", "slot": 0, "at_sample": 1920000}])
        # Case D: stale other-session / other-pid keys pruned, active + unrelated keys kept
        self.assertNotIn("hx_sv_arrrec_v1:/tmp/OtherSong:7070", r["dKeys"])
        self.assertNotIn("hx_sv_arrrec_v1:/tmp/TtlSong:9999", r["dKeys"])
        self.assertNotIn("hx_sv_bta_v1:/tmp/OtherSong:7070", r["dKeys"])
        self.assertNotIn("hx_sv_bta_v1:/tmp/TtlSong:9999", r["dKeys"])
        self.assertIn("hx_sv_bta_v1:/tmp/TtlSong:7070", r["dKeys"])
        self.assertIn("hx_user_pref", r["dKeys"])
        # Case E: Unconnected Demo boot does not prune active key; real connect resumes & prunes stale key
        self.assertTrue(r["eKeySurvivedDemoBoot"])
        self.assertEqual(r["eCaps"], [{"track_id": "t2", "slot": 0, "at_sample": 1920000}])
        self.assertNotIn("hx_sv_arrrec_v1:/tmp/OtherSong:9999", r["eKeys"])

    def test_simultaneous_leader_claims_on_broadcast_channel_never_leave_zero_leaders(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

/* Deferred BroadcastChannel queue so two tabs can claim concurrently before either receives the other's message */
function makeDeferredBC() {
  const peers = new Set();
  const queue = [];
  class DeferredBC {
    constructor() { this.onmessage = null; peers.add(this); }
    postMessage(data) {
      const copy = JSON.parse(JSON.stringify(data));
      queue.push({ from: this, data: copy });
    }
    close() { peers.delete(this); }
  }
  function flushAll() {
    while (queue.length) {
      const item = queue.shift();
      for (const p of peers) {
        if (p !== item.from && typeof p.onmessage === 'function') p.onmessage({ data: item.data });
      }
    }
  }
  return { DeferredBC, flushAll };
}

function makeTab(localStorage, BC, fixedNow) {
  const evs = {};
  const HX = {
    $: () => null, $$: () => [],
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: () => {}, toast: () => {}, info: () => {},
    exportBusy: () => false, exportRefused: () => false,
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: { connected: false, tools: [], has: () => false },
  };
  const FakeDate = function (...a) { return a.length ? new Date(...a) : new Date(fixedNow); };
  FakeDate.now = () => fixedNow;
  const ctx = {
    window: null, HX, localStorage, BroadcastChannel: BC,
    addEventListener: () => {},
    performance: { now: () => 1000 },
    requestAnimationFrame: () => 1,
    setTimeout: () => 1, clearTimeout: () => {},
    setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date: FakeDate, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.S.session = { name: 'Race', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64, loop: { on: false, start: 0, end: 16 }, tracks: [], returns: [], master: { id: 'M', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } } };
  load('js/transport.js');
  return HX;
}

/* Case 1: Writable localStorage + simultaneous BroadcastChannel 'leader' claims */
const sharedMap = new Map();
const sharedLS = {
  getItem: (k) => (sharedMap.has(k) ? sharedMap.get(k) : null),
  setItem: (k, v) => sharedMap.set(k, String(v)),
  removeItem: (k) => sharedMap.delete(k),
};
const bc1 = makeDeferredBC();
const t1 = makeTab(sharedLS, bc1.DeferredBC, 1770000001000);
const t2 = makeTab(sharedLS, bc1.DeferredBC, 1770000001000);
bc1.flushAll();
t1.tabLeader.claim(true);
t2.tabLeader.claim(true); /* both claim before either delivers 'leader' */
bc1.flushAll();
const case1Leaders = [t1.tabLeader.isLeader(), t2.tabLeader.isLeader()];

/* Case 2: Unwritable localStorage (BroadcastChannel-only) + simultaneous claims at identical timestamp */
const quotaLS = { getItem: () => null, setItem: () => { throw new Error('QuotaExceededError'); }, removeItem: () => {} };
const bc2 = makeDeferredBC();
const u1 = makeTab(quotaLS, bc2.DeferredBC, 1770000002000);
const u2 = makeTab(quotaLS, bc2.DeferredBC, 1770000002000);
bc2.flushAll();
u1.tabLeader.claim(true);
u2.tabLeader.claim(true);
bc2.flushAll();
const case2Leaders = [u1.tabLeader.isLeader(), u2.tabLeader.isLeader()];

console.log(JSON.stringify({ case1Leaders, case2Leaders }));
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        # Exactly one leader must survive in both cases (never [False, False] and never [True, True])
        self.assertEqual(r["case1Leaders"].count(True), 1)
        self.assertEqual(r["case2Leaders"].count(True), 1)

    def test_waiting_for_retrigger_counts_as_active_and_queued_for_arrangement_record_capture(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const captures = [];
const resizes = [];
const evs = {};
let nextReg = 1;
const HX = {
  $: () => null, $$: () => [],
  on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
  emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  log: () => {}, toast: () => {}, info: () => {},
  exportBusy: () => false, exportRefused: () => false,
  enginePid: 4040, engineSessionPath: '/tmp/M04Song',
  refreshRegions: async () => {},
  liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
  mcp: {
    connected: true,
    tools: ['cue_list', 'cue_launch', 'cue_stop', 'scene_launch', 'cue_capture_to_arrangement', 'region_resize_samples', 'track_get_regions', 'transport_play', 'transport_stop', 'transport_locate_sample'],
    has: (n) => HX.mcp.tools.includes(n),
    call: async (fn, args) => {
      if (fn === 'cue_capture_to_arrangement') {
        captures.push(args);
        return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 108679 };
      }
      if (fn === 'region_resize_samples') {
        resizes.push(args);
        return { resized: true };
      }
      return { ok: true };
    },
    play: async () => ({ sample: 0, rolling: true }),
    stop: async () => ({ sample: 217358, rolling: false }),
    locate: async () => ({}),
  },
};
let nowMs = 1000;
const ctx = {
  window: null,
  document: { querySelector: () => null, querySelectorAll: () => [], addEventListener: () => {} },
  HX,
  addEventListener: () => {},
  performance: { now: () => nowMs },
  requestAnimationFrame: () => 1,
  setTimeout: () => 1, clearTimeout: () => {},
  setInterval: () => 1, clearInterval: () => {},
  console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
};
ctx.window = ctx;
vm.createContext(ctx);
const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
load('js/store.js');
HX.S.ui.view = 'session';
HX.S.session = {
  name: 'M04Song', path: '/tmp/M04Song', tempo: 106, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [{ id: '23271', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
  returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
};
load('js/transport.js');
load('js/cues.js');

/* Exact M-04 scenario: Scene 0 clip upgraded to launchStyle='retrigger' plays in state='waiting_for_retrigger' across bar 1,
   then Scene 1 follow-action starts slot 1 at bar 2 (sample 108679), then stops at bar 3 (sample 217358). */
const stoppedSnap = {
  sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
  tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
    { slot: 0, name: 'Guitar A', state: 'stopped', launchStyle: 'retrigger', quantize: 'bar', lengthSeconds: 2.2641458, beats: 4, followAction: 'none' },
    { slot: 1, name: 'Guitar B', state: 'stopped', launchStyle: 'retrigger', quantize: 'bar', lengthSeconds: 2.2641458, beats: 4, followAction: 'none' },
  ] }],
};
const bar1RetrigPoll = {
  sample: 36000, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
    { slot: 0, name: 'Guitar A', state: 'waiting_for_retrigger', launchStyle: 'retrigger', quantize: 'bar', lengthSeconds: 2.2641458, beats: 4, positionFraction: 0.33, followAction: 'none' },
    { slot: 1, name: 'Guitar B', state: 'stopped', launchStyle: 'retrigger', quantize: 'bar', lengthSeconds: 2.2641458, beats: 4, followAction: 'none' },
  ] }],
};
const bar2Slot1RetrigPoll = {
  sample: 144679, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: 1, slots: [
    { slot: 0, name: 'Guitar A', state: 'stopped', launchStyle: 'retrigger', quantize: 'bar', lengthSeconds: 2.2641458, beats: 4, followAction: 'none' },
    { slot: 1, name: 'Guitar B', state: 'waiting_for_retrigger', launchStyle: 'retrigger', quantize: 'bar', lengthSeconds: 2.2641458, beats: 4, positionFraction: 0.33, followAction: 'none' },
  ] }],
};

(async () => {
  HX.cues.apply(stoppedSnap);
  await HX.locate(0);
  HX.toggleRec();
  await HX.launchScene(0);
  nowMs = 1750;
  HX.cues.apply(bar1RetrigPoll, HX.cues._seq());
  const activeAfterPoll0 = HX.cues.arrRec.active['23271'] ? { slot: HX.cues.arrRec.active['23271'].slot, launchSample: HX.cues.arrRec.active['23271'].launchSample } : null;
  /* Scene Follow switches to slot 1 (which also enters waiting_for_retrigger!) */
  nowMs = 4014;
  HX.cues.apply(bar2Slot1RetrigPoll, HX.cues._seq());
  const activeAfterBar2 = HX.cues.arrRec.active['23271'] ? { slot: HX.cues.arrRec.active['23271'].slot, launchSample: HX.cues.arrRec.active['23271'].launchSample } : null;
  nowMs = 5528;
  await HX.stop();

  console.log(JSON.stringify({ activeAfterPoll0, activeAfterBar2, captures }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        self.assertEqual(r["activeAfterPoll0"], {"slot": 0, "launchSample": 0})
        self.assertEqual(r["activeAfterBar2"], {"slot": 1, "launchSample": 108679})
        self.assertEqual(r["captures"], [
            {"track_id": "23271", "slot": 0, "at_sample": 0},
            {"track_id": "23271", "slot": 1, "at_sample": 108679},
        ])

    def test_m09_multitab_session_record_clears_follower_btn_and_arr_rec_captures_loop_playback(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const sharedLocal = new Map();
const sharedLocalStorage = {
  get length() { return sharedLocal.size; },
  key: (i) => Array.from(sharedLocal.keys())[i] || null,
  getItem: (k) => (sharedLocal.has(k) ? sharedLocal.get(k) : null),
  setItem: (k, v) => sharedLocal.set(k, String(v)),
  removeItem: (k) => sharedLocal.delete(k),
};
const channels = new Map();
class MockBroadcastChannel {
  constructor(name) {
    this.name = name;
    this.onmessage = null;
    if (!channels.has(name)) channels.set(name, new Set());
    channels.get(name).add(this);
  }
  postMessage(data) {
    const copy = JSON.parse(JSON.stringify(data));
    for (const ch of (channels.get(this.name) || [])) {
      if (ch !== this && typeof ch.onmessage === 'function') ch.onmessage({ data: copy });
    }
  }
  close() { const s = channels.get(this.name); if (s) s.delete(this); }
}

const captures = [];
let recordedSlotInEngine = null;
let engineSample = 108679;
let engineRolling = true;

function makeTab(name) {
  class ClassList {
    constructor() { this._s = new Set(); }
    add(...cs) { cs.filter(Boolean).forEach((c) => this._s.add(c)); }
    remove(...cs) { cs.forEach((c) => this._s.delete(c)); }
    toggle(c, f) { const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; }
    contains(c) { return this._s.has(c); }
  }
  class El {
    constructor(id) { this.id = id; this.attributes = {}; this.dataset = {}; this.classList = new ClassList(); }
    setAttribute(k, v) { this.attributes[k] = String(v); }
    getAttribute(k) { return this.attributes[k] !== undefined ? this.attributes[k] : null; }
  }
  const btnSessionRec = new El('btnSessionRec');
  const els = { '#btnBackToArr': new El('btnBackToArr'), '#btnSessionRec': btnSessionRec };
  const evs = {};
  const winListeners = {};
  let nowMs = 1000;
  const HX = {
    $: (s) => els[s] || null, $$: (s) => (els[s] ? [els[s]] : []),
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: () => {}, toast: () => {}, info: () => {},
    exportBusy: () => false, exportRefused: () => false,
    enginePid: 9090, engineSessionPath: '/tmp/M09Song',
    refreshRegions: async () => {},
    commit: async () => {},
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: {
      connected: true,
      tools: [
        'cue_list', 'cue_launch', 'cue_stop', 'cue_set_props', 'cue_record_arm', 'cue_record_stop',
        'cue_capture_to_arrangement', 'region_resize_samples', 'track_get_regions', 'track_get_info',
        'track_set_rec_enable', 'transport_play', 'transport_stop', 'transport_locate_sample',
      ],
      has: (n) => HX.mcp.tools.includes(n),
      call: async (fn, args) => {
        if (fn === 'track_get_info') return { recEnabled: false };
        if (fn === 'track_set_rec_enable') return { ok: true };
        if (fn === 'cue_record_arm') return { ok: true };
        if (fn === 'cue_record_stop') {
          recordedSlotInEngine = { slot: args.slot, regionId: 'recReg-' + args.slot, name: 'RecTake', state: 'stopped', quantize: 'bar', lengthSeconds: 2.2641458, beats: 4, followAction: 'again', recordState: 'disabled' };
          return { hasClip: true, regionId: 'recReg-' + args.slot, recordState: 'disabled' };
        }
        if (fn === 'cue_list') {
          const slots = recordedSlotInEngine ? [Object.assign({}, recordedSlotInEngine)] : [];
          return { sample: engineSample, sampleRate: 48000, rolling: engineRolling, scenes: 8, tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots }] };
        }
        if (fn === 'cue_set_props') {
          if (recordedSlotInEngine && args.follow_action) recordedSlotInEngine.followAction = args.follow_action;
          return { ok: true };
        }
        if (fn === 'cue_launch') return { ok: true };
        if (fn === 'cue_capture_to_arrangement') {
          captures.push([name, args]);
          return { trackId: args.track_id, slot: args.slot, regionId: 'arrReg-1', startSample: args.at_sample, lengthSamples: 108679 };
        }
        if (fn === 'region_resize_samples') return { resized: true };
        return { ok: true };
      },
      play: async () => ({ sample: engineSample, rolling: true }),
      stop: async () => ({ sample: engineSample + 108679, rolling: false }),
      locate: async () => ({}),
    },
  };
  const doc = {
    getElementById: (id) => (id === 'btnSessionRec' ? btnSessionRec : null),
    querySelector: (s) => els[s] || null,
    querySelectorAll: () => [],
    addEventListener: () => {},
  };
  const ctx = {
    window: null, document: doc, HX, localStorage: sharedLocalStorage, BroadcastChannel: MockBroadcastChannel,
    addEventListener: (t, fn) => ((winListeners[t] = winListeners[t] || []).push(fn)),
    performance: { now: () => nowMs },
    setNow: (v) => { nowMs = v; },
    requestAnimationFrame: () => 1,
    setTimeout: (fn, ms) => { if (ms <= 50) fn(); return 1; }, clearTimeout: () => {},
    setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'M09Song', path: '/tmp/M09Song', tempo: 106, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
    loop: { on: false, start: 0, end: 16 },
    tracks: [{ id: '23271', name: 'Guitar', kind: 'audio', real: true, arm: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
  };
  load('js/transport.js');
  load('js/cues.js');
  load('js/launch.js');
  load('js/session_record.js');
  return { ctx, HX, btnSessionRec };
}

(async () => {
  /* Part A: Multi-tab Session Record — follower starts on slot 6, leader stops -> follower #btnSessionRec MUST clear! */
  const t1 = makeTab('tab1');
  const t2 = makeTab('tab2');
  const emptyCues = { sample: 0, sampleRate: 48000, rolling: false, scenes: 8, tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [] }] };
  t1.HX.cues.apply(emptyCues);
  t2.HX.cues.apply(emptyCues);

  await t2.HX.launch.startSlotRecord('23271', 6);
  t1.HX.cues.apply({ sample: 24000, sampleRate: 48000, rolling: true, scenes: 8, tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [] }] });
  const duringRec = {
    t1Active: t1.HX.launch.isSessionRecordActive(),
    t1Lit: t1.btnSessionRec.classList.contains('on'),
    t2Active: t2.HX.launch.isSessionRecordActive(),
    t2Lit: t2.btnSessionRec.classList.contains('on'),
  };

  /* Leader tab1 stops Session Record! */
  await t1.HX.launch.toggleSessionRecord();
  /* Also simulate a cues poll on follower tab2 */
  t2.HX.cues.apply({ sample: 120000, sampleRate: 48000, rolling: true, scenes: 8, tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: 6, slots: [Object.assign({}, recordedSlotInEngine, { state: 'running' })] }] });
  const afterStop = {
    t1Active: t1.HX.launch.isSessionRecordActive(),
    t1Lit: t1.btnSessionRec.classList.contains('on'),
    t2Active: t2.HX.launch.isSessionRecordActive(),
    t2Lit: t2.btnSessionRec.classList.contains('on'),
    t2Aria: t2.btnSessionRec.getAttribute('aria-pressed'),
  };

  /* Part B: Session Record while Arrangement Record ON -> loop playback MUST capture into Arrangement! */
  recordedSlotInEngine = null;
  engineSample = 108679;
  t1.HX.T.playing = true; t1.HX.T.anchorBeat = 4; t1.HX.T.anchorT = 1000;
  t1.HX.toggleRec();
  await t1.HX.launch.startSlotRecord('23271', 5);
  await t1.HX.launch.stopSlotRecord('23271', 5, { pollIntervalMs: 10 });
  const queuedOrActiveAfterStopRec = !!(t1.HX.cues.arrRec.queued['23271'] || t1.HX.cues.arrRec.active['23271']);
  /* Engine confirms slot 5 playing at bar 2 (sample 160000), then Stop at bar 3 (sample 217358) */
  t1.ctx.setNow(2100);
  t1.HX.cues.apply({
    sample: 160000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: 5, slots: [
      Object.assign({}, recordedSlotInEngine, { state: 'running', positionFraction: 0.47 }),
    ] }],
  }, t1.HX.cues._seq());
  const activeMidLoop = t1.HX.cues.arrRec.active['23271'] ? t1.HX.cues.arrRec.active['23271'].slot : null;
  t1.ctx.setNow(3400);
  await t1.HX.stop();

  console.log(JSON.stringify({ duringRec, afterStop, queuedOrActiveAfterStopRec, activeMidLoop, captures }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        # Part A: both lit during rec, BOTH cleared after leader stops
        self.assertTrue(r["duringRec"]["t1Lit"])
        self.assertTrue(r["duringRec"]["t2Lit"])
        self.assertFalse(r["afterStop"]["t1Active"])
        self.assertFalse(r["afterStop"]["t1Lit"])
        self.assertFalse(r["afterStop"]["t2Active"])
        self.assertFalse(r["afterStop"]["t2Lit"])
        self.assertEqual(r["afterStop"]["t2Aria"], "false")
        # Part B: Session Record -> Loop playback during Arrangement Record captures region
        self.assertTrue(r["queuedOrActiveAfterStopRec"])
        self.assertEqual(r["activeMidLoop"], 5)
        self.assertEqual(len(r["captures"]), 1)
        self.assertEqual(r["captures"][0][1]["slot"], 5)

    def test_m12_meters_1_to_99_scene_tempo_during_arr_rec_preserves_bar1_and_start_playback_with_rec(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

let startWithRecSetting = true;
const evs = {};
const toasts = [];
let playCalls = 0;
const HX = {
  $: () => null, $$: () => [],
  on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
  emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  log: () => {},
  toast: (m) => toasts.push(String(m)),
  info: () => {},
  exportBusy: () => false, exportRefused: () => false,
  settings: {
    get: (sec, key) => (sec === 'record_warp_launch' && key === 'start_playback_with_rec' ? startWithRecSetting : undefined),
  },
  liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
  mcp: {
    connected: true,
    tools: ['tempo_get_map', 'tempo_set_points', 'tempo_set_meter', 'transport_play', 'transport_stop', 'transport_locate_sample'],
    has: (n) => HX.mcp.tools.includes(n),
    call: async () => ({}),
    play: async () => { playCalls++; return { sample: 0, rolling: true }; },
    stop: async () => ({ sample: 0, rolling: false }),
    locate: async () => ({}),
  },
};
const ctx = {
  window: null,
  document: { querySelector: () => null, querySelectorAll: () => [], addEventListener: () => {} },
  HX,
  addEventListener: () => {},
  performance: { now: () => 1000 },
  requestAnimationFrame: () => 1,
  setTimeout: () => 1, clearTimeout: () => {},
  setInterval: () => 1, clearInterval: () => {},
  console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
};
ctx.window = ctx;
vm.createContext(ctx);
const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
load('js/util.js');
load('js/mock.js');
load('js/store.js');
HX.S.session = {
  name: 'M12Song', path: '/tmp/M12Song', tempo: 106, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [], returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
};
const eng = HX.makeMockTempoEngine({ bpm: 106 });
HX.mcp.call = (n, a) => eng.call(n, a);
load('js/transport.js');

(async () => {
  /* 1) Meter parsing & setMeter: accept 1..99 / {1,2,4,8,16}, reject 100/4 and 4/32 */
  const m40 = await HX.tempo.setMeter('40/4');
  const m99 = await HX.tempo.setMeter('99/16');
  const m100 = await HX.tempo.setMeter('100/4');
  const m32den = await HX.tempo.setMeter('4/32');
  await HX.tempo.setMeter('4/4');

  /* 2) Scene tempo during Arrangement Record at bar 5 MUST NOT overwrite bar 1|1|0 */
  startWithRecSetting = false;
  await HX.locate(16); /* bar 5 beat 1 in 4/4 */
  HX.toggleRec();
  const playingWhenPrefOff = HX.T.playing;
  const setBpmOk = await HX.tempo.setBpm(132);
  const temposAfter = eng.tempos.map((t) => ({ bar: t.bbt.bar, beat: t.bbt.beat, bpm: t.bpm }));
  HX.toggleRec(); /* rec off */

  /* 3) start_playback_with_rec = true starts playback immediately when global Record is engaged */
  startWithRecSetting = true;
  HX.T.playing = false;
  playCalls = 0;
  HX.toggleRec();
  const playingWhenPrefOn = HX.T.playing;
  const playCallsWhenPrefOn = playCalls;

  console.log(JSON.stringify({ m40, m99, m100, m32den, playingWhenPrefOff, setBpmOk, temposAfter, playingWhenPrefOn, playCallsWhenPrefOn }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        # 1) Meters 1..99 / {1,2,4,8,16}
        self.assertTrue(r["m40"])
        self.assertTrue(r["m99"])
        self.assertFalse(r["m100"])
        self.assertFalse(r["m32den"])
        # 2) Scene tempo during Arrangement Record writes bar 5 without overwriting bar 1|1|0
        self.assertFalse(r["playingWhenPrefOff"])
        self.assertTrue(r["setBpmOk"])
        self.assertEqual(r["temposAfter"], [
            {"bar": 1, "beat": 1, "bpm": 106},
            {"bar": 5, "beat": 1, "bpm": 132},
        ])
        # 3) start_playback_with_rec = true begins transport playback immediately on toggleRec()
        self.assertTrue(r["playingWhenPrefOn"])
        self.assertEqual(r["playCallsWhenPrefOn"], 1)

    def test_back_to_arrangement_emits_event_in_engine_demo_and_multitab_sync(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const sharedLocal = new Map();
const sharedLS = {
  getItem: (k) => (sharedLocal.has(k) ? sharedLocal.get(k) : null),
  setItem: (k, v) => sharedLocal.set(k, String(v)),
  removeItem: (k) => sharedLocal.delete(k),
};
const channels = new Map();
class MockBC {
  constructor(name) { this.name = name; this.onmessage = null; if (!channels.has(name)) channels.set(name, new Set()); channels.get(name).add(this); }
  postMessage(data) { const c = JSON.parse(JSON.stringify(data)); for (const ch of (channels.get(this.name) || [])) if (ch !== this && ch.onmessage) ch.onmessage({ data: c }); }
  close() { const s = channels.get(this.name); if (s) s.delete(this); }
}

function makeTab(connected) {
  const evs = {};
  const btaEvents = [];
  const HX = {
    $: () => null, $$: () => [],
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: () => {}, toast: () => {}, info: () => {},
    exportBusy: () => false, exportRefused: () => false,
    enginePid: 5151, engineSessionPath: '/tmp/BtaEvSong',
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: {
      connected,
      tools: connected ? ['cue_list', 'cue_launch', 'cue_stop'] : [],
      has: (n) => connected && ['cue_list', 'cue_launch', 'cue_stop'].includes(n),
      call: async () => ({ ok: true }),
      play: async () => ({}),
      stop: async () => ({}),
      locate: async () => ({}),
    },
  };
  const ctx = {
    window: null, HX, localStorage: sharedLS, BroadcastChannel: MockBC,
    addEventListener: () => {},
    performance: { now: () => 1000 },
    requestAnimationFrame: () => 1,
    setTimeout: () => 1, clearTimeout: () => {},
    setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.S.session = { name: 'BtaEvSong', path: '/tmp/BtaEvSong', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64, loop: { on: false, start: 0, end: 16 }, tracks: [], returns: [], master: { id: 'M', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } } };
  load('js/transport.js');
  load('js/cues.js');
  HX.on('back-to-arrangement', (payload) => btaEvents.push(payload));
  return { HX, btaEvents };
}

(async () => {
  /* 1) Engine mode + multi-tab sync */
  const t1 = makeTab(true);
  const t2 = makeTab(true);
  t1.HX.T.playing = true;
  await t1.HX.backToArrangement();

  /* 2) Demo mode */
  const demo = makeTab(false);
  demo.HX.T.playing = true;
  await demo.HX.backToArrangement();

  console.log(JSON.stringify({ t1: t1.btaEvents, t2: t2.btaEvents, demo: demo.btaEvents }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        self.assertEqual(len(r["t1"]), 1)
        self.assertTrue(r["t1"][0]["rolling"])
        self.assertFalse(r["t1"][0]["demo"])
        self.assertEqual(len(r["t2"]), 1)
        self.assertTrue(r["t2"][0]["fromSync"])
        self.assertEqual(len(r["demo"]), 1)
        self.assertTrue(r["demo"][0]["rolling"])
        self.assertTrue(r["demo"][0]["demo"])

    def test_r4_1_stop_track_clip_honors_opts_now_immediate_stop(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const mcpCalls = [];
const evs = {};
let nowMs = 1000;
const HX = {
  $: () => null, $$: () => [],
  on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
  emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  log: () => {}, toast: () => {}, info: () => {},
  exportBusy: () => false, exportRefused: () => false,
  enginePid: 6161, engineSessionPath: '/tmp/R41Song',
  refreshRegions: async () => {},
  liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
  mcp: {
    connected: true,
    tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_capture_to_arrangement', 'region_resize_samples', 'track_get_regions', 'transport_play', 'transport_stop', 'transport_locate_sample'],
    has: (n) => HX.mcp.tools.includes(n),
    call: async (fn, args) => {
      mcpCalls.push([fn, args]);
      if (fn === 'cue_capture_to_arrangement') {
        return { trackId: args.track_id, slot: args.slot, regionId: 'r1', startSample: args.at_sample, lengthSamples: 96000 };
      }
      return { ok: true };
    },
    play: async () => ({ sample: 0, rolling: true }),
    stop: async () => ({ sample: 48000, rolling: false }),
    locate: async () => ({}),
  },
};
const ctx = {
  window: null, HX,
  addEventListener: () => {},
  performance: { now: () => nowMs },
  requestAnimationFrame: () => 1,
  setTimeout: () => 1, clearTimeout: () => {},
  setInterval: () => 1, clearInterval: () => {},
  console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
};
ctx.window = ctx;
vm.createContext(ctx);
const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
load('js/store.js');
HX.S.ui.view = 'session';
HX.S.session = {
  name: 'R41Song', path: '/tmp/R41Song', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [{ id: '23271', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
  returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
};
load('js/transport.js');
load('js/cues.js');

const runningSnap = () => ({
  sample: 24000, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
    { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0.125, followAction: 'again' },
  ] }],
});

(async () => {
  /* 1) Running clip + Arrangement Record ON: stopTrackClip(tid, { now: true }) MUST pass now:true to cue_stop AND close rec.active immediately at curBeat (beat 1 = 24000), NOT snap stoppingAt to next bar (96000) */
  HX.cues.apply({ sample: 0, sampleRate: 48000, rolling: false, scenes: 8, tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [{ slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8, followAction: 'again' }] }] });
  await HX.locate(0);
  HX.toggleRec();
  await HX.launch('23271', 0);
  nowMs = 1500; /* +1 beat at 120 BPM = 24000 samples (mid-bar) */
  HX.cues.apply(runningSnap(), HX.cues._seq());
  mcpCalls.length = 0;
  await HX.stopTrackClip('23271', { now: true });
  const stopNowCall = mcpCalls.find((c) => c[0] === 'cue_stop');
  const activeAfterNow = Object.keys(HX.cues.arrRec.active);
  const stoppingAtAfterNow = HX.cues.arrRec.stoppingAt['23271'];
  const completedAfterNow = HX.cues.arrRec.completed.map((s) => ({ startSample: s.startSample, endSample: s.endSample }));

  /* 2) Running clip WITHOUT opts.now still sends quantized cue_stop (no now:true) and sets stoppingAt to next bar (96000) */
  HX.cues.arrRec.completed.length = 0;
  nowMs = 1000;
  HX.T.anchorBeat = 0; HX.T.anchorT = 1000; HX.T.playing = true;
  await HX.launch('23271', 0);
  nowMs = 1500;
  HX.cues.apply(runningSnap(), HX.cues._seq());
  mcpCalls.length = 0;
  await HX.stopTrackClip('23271');
  const stopQuantCall = mcpCalls.find((c) => c[0] === 'cue_stop');
  const stoppingAtAfterQuant = HX.cues.arrRec.stoppingAt['23271'];

  console.log(JSON.stringify({ stopNowCall, activeAfterNow, stoppingAtAfterNow, completedAfterNow, stopQuantCall, stoppingAtAfterQuant }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        self.assertEqual(r["stopNowCall"], ["cue_stop", {"track_id": "23271", "now": True}])
        self.assertEqual(r["activeAfterNow"], [])
        self.assertIsNone(r.get("stoppingAtAfterNow"))
        self.assertEqual(r["completedAfterNow"], [{"startSample": 0, "endSample": 24000}])
        self.assertEqual(r["stopQuantCall"], ["cue_stop", {"track_id": "23271"}])
        self.assertEqual(r["stoppingAtAfterQuant"], 96000)

    def test_r4_4_launch_forwards_velocity_and_legato_opts_to_engine_and_demo(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

function makeEnv(connected) {
  const mcpCalls = [];
  const evs = {};
  let nowMs = 1000;
  const HX = {
    $: () => null, $$: () => [],
    on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
    emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    log: () => {}, toast: () => {}, info: () => {},
    exportBusy: () => false, exportRefused: () => false,
    enginePid: 6262, engineSessionPath: '/tmp/R44Song',
    liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
    mcp: {
      connected,
      tools: connected ? ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop'] : [],
      has: (n) => connected && ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop'].includes(n),
      call: async (fn, args) => { mcpCalls.push([fn, args]); return { ok: true }; },
      play: async () => ({ sample: 0, rolling: true }),
      stop: async () => ({ sample: 0, rolling: false }),
      locate: async () => ({}),
    },
  };
  const ctx = {
    window: null, HX,
    addEventListener: () => {},
    performance: { now: () => nowMs },
    setNow: (v) => { nowMs = v; },
    requestAnimationFrame: () => 1,
    setTimeout: () => 1, clearTimeout: () => {},
    setInterval: () => 1, clearInterval: () => {},
    console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
  load('js/store.js');
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'R44Song', path: '/tmp/R44Song', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
    loop: { on: false, start: 0, end: 16 },
    tracks: [{ id: '23271', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
  };
  HX.S.scenes = [
    { name: 'Scene 1', slots: [{ clipId: 'c0', len: 4 }] },
    { name: 'Scene 2', slots: [{ clipId: 'c1', len: 4 }] },
  ];
  load('js/transport.js');
  load('js/cues.js');
  return { ctx, HX, mcpCalls };
}

(async () => {
  /* 1) Engine mode: velocity & legato forwarded to cue_launch (velocity clamped 0..1; no spurious keys when omitted) */
  const eng = makeEnv(true);
  eng.HX.cues.apply({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 4.0, beats: 8 },
    ] }],
  });
  await eng.HX.launch('23271', 0, { velocity: 0.75, legato: true });
  const engCallBoth = eng.mcpCalls.filter((c) => c[0] === 'cue_launch').pop();
  await eng.HX.launch('23271', 0, { velocity: 1.5 });
  const engCallClamped = eng.mcpCalls.filter((c) => c[0] === 'cue_launch').pop();
  await eng.HX.launch('23271', 0);
  const engCallPlain = eng.mcpCalls.filter((c) => c[0] === 'cue_launch').pop();

  /* 2) Demo mode: velocity & legato forwarded to mock.launch and preserved on S.launched[trackId] */
  const demo = makeEnv(false);
  await demo.HX.launch('23271', 0, { velocity: 0.6 });
  const demoFirst = Object.assign({}, demo.HX.S.launched['23271']);
  demo.ctx.setNow(1750); /* +1.5 beats at 120 BPM */
  await demo.HX.launch('23271', 1, { velocity: 0.8, legato: true });
  const demoLegato = Object.assign({}, demo.HX.S.launched['23271']);

  console.log(JSON.stringify({ engCallBoth, engCallClamped, engCallPlain, demoFirst, demoLegato }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        self.assertEqual(r["engCallBoth"], ["cue_launch", {"track_id": "23271", "slot": 0, "velocity": 0.75, "legato": True}])
        self.assertEqual(r["engCallClamped"], ["cue_launch", {"track_id": "23271", "slot": 0, "velocity": 1}])
        self.assertEqual(r["engCallPlain"], ["cue_launch", {"track_id": "23271", "slot": 0}])
        self.assertEqual(r["demoFirst"]["velocity"], 0.6)
        self.assertEqual(r["demoLegato"]["velocity"], 0.8)
        self.assertTrue(r["demoLegato"]["legato"])
        self.assertAlmostEqual(r["demoLegato"]["phaseOffset"], 1.5, places=3)

    def test_spd_bug_a_play_with_locate_sets_grace_before_awaits_and_survives_20hz_ws_frames(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

let nowMs = 5000;
const evs = {};
let locateResolvers = [];
let playResolvers = [];
let playCalls = 0;
let stopCalls = 0;
let graceAtEmit = null;

const HX = {
  $: () => null, $$: () => [],
  on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
  emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  log: () => {}, toast: () => {}, info: () => {},
  exportBusy: () => false, exportRefused: () => false,
  liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
  mcp: {
    connected: true,
    tools: ['transport_play', 'transport_stop', 'transport_locate_sample'],
    has: (n) => HX.mcp.tools.includes(n),
    call: async () => ({}),
    locate: () => new Promise((resolve) => locateResolvers.push(() => resolve({ ok: true }))),
    play: () => { playCalls++; return new Promise((resolve) => playResolvers.push(() => resolve({ rolling: true }))); },
    stop: async () => { stopCalls++; return { rolling: false }; },
  },
};
const ctx = {
  window: null, HX,
  addEventListener: () => {},
  performance: { now: () => nowMs },
  requestAnimationFrame: () => 1,
  setTimeout: () => 1, clearTimeout: () => {},
  setInterval: () => 1, clearInterval: () => {},
  console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
};
ctx.window = ctx;
vm.createContext(ctx);
const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
load('js/store.js');
HX.S.session = {
  name: 'SpdBugA', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 8, end: 16 },
  tracks: [], returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
};
load('js/transport.js');

/* Mirror live.js applyTransport(rolling, sample) WS 20 Hz meter-frame handler */
function wsMeterFrame(rolling, sample) {
  const T = HX.T;
  if (nowMs < T.graceUntil && rolling !== T.playing) return;
  if (rolling !== T.playing) {
    T.playing = rolling;
    if (!rolling) T.stopBeat = sample / 48000 * 2;
    HX.emit('transport');
  }
}

HX.on('transport', () => {
  if (graceAtEmit === null && HX.T.playing) graceAtEmit = HX.T.graceUntil;
});

(async () => {
  /* 1) 5/5 plays with fromBeat locate under 20 Hz (every 50 ms) WS rolling:false frames during locate & play */
  let playsSucceeded = 0;
  for (let i = 0; i < 5; i++) {
    HX.T.playing = false;
    HX.T.graceUntil = 0;
    const beforeCalls = playCalls;
    const p = HX.play(16);
    /* Simulate 20 Hz WS rolling:false frames arriving during locate (4 frames = 200ms on runs 0..3; 34 frames = 1700ms slow locate on run 4) */
    const framesDuringLocate = (i === 4) ? 34 : 4;
    for (let f = 0; f < framesDuringLocate; f++) {
      nowMs += 50;
      wsMeterFrame(false, 0);
    }
    const playingMidLocate = HX.T.playing;
    /* Complete locate */
    const locDone = locateResolvers.shift();
    if (locDone) locDone();
    await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
    /* Simulate 10 more 20 Hz WS rolling:false frames (500ms) arriving while transport_play RPC is still in flight
       (on run 4, total elapsed is 1700 + 500 = 2200 ms > 2000 ms, verifying grace is refreshed after locate!) */
    for (let f = 0; f < 10; f++) {
      nowMs += 50;
      wsMeterFrame(false, 384000);
    }
    const playingMidPlay = HX.T.playing;
    const playDone = playResolvers.shift();
    if (playDone) playDone();
    await p;
    if (playingMidLocate && playingMidPlay && HX.T.playing && playCalls === beforeCalls + 1) playsSucceeded++;
  }

  /* 2) Rapid Play(16) -> Stop while locate is still pending MUST cancel the stale transport_play */
  HX.T.playing = false;
  HX.T.graceUntil = 0;
  const playCallsBeforeCancel = playCalls;
  const pPlay = HX.play(16);
  const pStop = HX.stop();
  const locDone2 = locateResolvers.shift();
  if (locDone2) locDone2();
  await Promise.resolve(); await Promise.resolve(); await Promise.resolve();
  while (playResolvers.length) playResolvers.shift()();
  await Promise.all([pPlay, pStop]);
  const playCallsAfterCancel = playCalls - playCallsBeforeCancel;

  console.log(JSON.stringify({
    graceSetBeforeEmit: graceAtEmit != null && graceAtEmit >= 7000,
    playsSucceeded,
    playCallsAfterCancel,
    playingAfterCancel: HX.T.playing,
  }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        self.assertTrue(r["graceSetBeforeEmit"])
        self.assertEqual(r["playsSucceeded"], 5)
        self.assertEqual(r["playCallsAfterCancel"], 0)
        self.assertFalse(r["playingAfterCancel"])

    def test_r6_1_none_quantize_same_track_handover_writes_two_contiguous_non_overlapping_regions(self):
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

const captures = [];
const resizes = [];
const evs = {};
let nextReg = 1;
let nowMs = 1000;
let launchResolver = null;

const HX = {
  $: () => null, $$: () => [],
  on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
  emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  log: () => {}, toast: () => {}, info: () => {},
  exportBusy: () => false, exportRefused: () => false,
  enginePid: 7171, engineSessionPath: '/tmp/R61Song',
  refreshRegions: async () => {},
  liveEngine: { kick: () => {}, rec: async () => {}, loop: async () => ({}) },
  mcp: {
    connected: true,
    tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_capture_to_arrangement', 'region_resize_samples', 'track_get_regions', 'transport_play', 'transport_stop', 'transport_locate_sample'],
    has: (n) => HX.mcp.tools.includes(n),
    call: async (fn, args) => {
      if (fn === 'cue_launch' && args.slot === 1) {
        return new Promise((resolve) => { launchResolver = () => resolve({ ok: true }); });
      }
      if (fn === 'cue_capture_to_arrangement') {
        const rid = 'r' + (nextReg++);
        captures.push({ id: rid, track_id: args.track_id, slot: args.slot, at_sample: args.at_sample, end_sample: args.at_sample + 192000 });
        return { trackId: args.track_id, slot: args.slot, regionId: rid, startSample: args.at_sample, lengthSamples: 192000 };
      }
      if (fn === 'region_resize_samples') {
        resizes.push(args);
        const c = captures.find((x) => x.id === args.regionId);
        if (c) { c.at_sample = args.startSample; c.end_sample = args.endSample; }
        return { resized: true };
      }
      return { ok: true };
    },
    play: async () => ({ sample: 0, rolling: true }),
    stop: async () => ({ sample: 67200, rolling: false }),
    locate: async () => ({}),
  },
};
const ctx = {
  window: null, HX,
  addEventListener: () => {},
  performance: { now: () => nowMs },
  requestAnimationFrame: () => 1,
  setTimeout: () => 1, clearTimeout: () => {},
  setInterval: () => 1, clearInterval: () => {},
  console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
};
ctx.window = ctx;
vm.createContext(ctx);
const load = (rel) => vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
load('js/store.js');
HX.S.ui.view = 'session';
HX.S.session = {
  name: 'R61Song', path: '/tmp/R61Song', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [{ id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } }],
  returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
};
load('js/transport.js');
load('js/cues.js');

const initSnap = {
  sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
  tracks: [{ trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: -1, slots: [
    { slot: 0, name: 'Loop A', state: 'stopped', quantize: 'none', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    { slot: 1, name: 'Loop B', state: 'stopped', quantize: 'none', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
  ] }],
};
const slot0Running = (sample) => ({
  sample, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [{ trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: 0, slots: [
    { slot: 0, name: 'Loop A', state: 'running', quantize: 'none', lengthSeconds: 4.0, beats: 8, positionFraction: sample / 192000, followAction: 'again' },
    { slot: 1, name: 'Loop B', state: 'stopped', quantize: 'none', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
  ] }],
});
const slot1Running = (sample, startSample) => ({
  sample, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [{ trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: 1, slots: [
    { slot: 0, name: 'Loop A', state: 'stopped', quantize: 'none', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    { slot: 1, name: 'Loop B', state: 'running', quantize: 'none', lengthSeconds: 4.0, beats: 8, positionFraction: Math.max(0, (sample - startSample) / 192000), followAction: 'again' },
  ] }],
});

(async () => {
  HX.cues.apply(initSnap);
  await HX.locate(0);
  HX.toggleRec();
  await HX.launch('23271', 0);
  nowMs = 1300; /* 0.3s = 14400 samples */
  HX.cues.apply(slot0Running(14400), HX.cues._seq());

  /* Start a cue_list poll BEFORE slot 1 launch, then fire None-quantize handover to slot 1 at 0.6s (28800 samples) */
  const stalePollSeq = HX.cues._seq();
  const stalePollGen = HX.cues._launchGen().doneGen;
  nowMs = 1600; /* 0.6s = 28800 samples */
  const launchP = HX.launch('23271', 1);

  /* Stale in-flight poll arrives WHILE cue_launch(slot 1) is in flight, still reporting outgoing playingSlot: 0! */
  nowMs = 1650;
  HX.cues.apply(slot0Running(31200), stalePollSeq, stalePollGen);

  /* Finish cue_launch(slot 1), and also simulate one post-RPC RT-lag poll still reporting outgoing slot 0 */
  if (launchResolver) launchResolver();
  await launchP;
  nowMs = 1700;
  HX.cues.apply(slot0Running(33600), HX.cues._seq(), HX.cues._launchGen().doneGen);

  /* Engine confirms slot 1 running at 0.9s (43200 samples), then Stop at 1.4s (67200 samples) */
  nowMs = 1900;
  HX.cues.apply(slot1Running(43200, 28800), HX.cues._seq(), HX.cues._launchGen().doneGen);
  nowMs = 2400;
  await HX.stop();

  console.log(JSON.stringify({ captures }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        caps = sorted(r["captures"], key=lambda c: (c["at_sample"], c["slot"]))
        # Exactly 2 regions (slot 0 followed by slot 1) with NO overlap
        self.assertEqual(len(caps), 2, caps)
        self.assertEqual(caps[0]["slot"], 0)
        self.assertEqual(caps[1]["slot"], 1)
        self.assertEqual(caps[0]["at_sample"], 0)
        self.assertEqual(caps[0]["end_sample"], 28800)
        self.assertEqual(caps[1]["at_sample"], 28800)
        self.assertEqual(caps[1]["end_sample"], 67200)
        self.assertLessEqual(caps[0]["end_sample"], caps[1]["at_sample"])

    def test_r6_2_per_track_back_to_arrangement_engine_fallback_and_events(self):
        """R6-2: HX.backToArrangement(trackId) returns only that track using cue_back_to_arrangement
        ({track_id}) when advertised, falls back gracefully to cue_stop({track_id, now:true})
        otherwise, emits 'back-to-arrangement' with trackId, syncs across tabs, and keeps global
        HX.backToArrangement() returning all tracks."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = %s;

function makeClassList(init = []) {
  const s = new Set(init);
  return {
    add: (c) => s.add(c),
    remove: (c) => s.delete(c),
    toggle: (c, f) => { if (f === undefined) { if (s.has(c)) s.delete(c); else s.add(c); } else if (f) s.add(c); else s.delete(c); },
    contains: (c) => s.has(c),
    toArray: () => Array.from(s),
  };
}
function makeBtn(id) {
  const attrs = {};
  return { id, classList: makeClassList(), setAttribute: (k, v) => { attrs[k] = String(v); }, getAttribute: (k) => attrs[k] || null };
}

function bootEnv(opts) {
  const bus = {};
  const calls = [];
  const btaEvents = [];
  const broadcasts = [];
  const btnBta = makeBtn('btnBackToArr');
  const storage = {};
  const tools = new Set(opts.tools || ['cue_list', 'cue_launch', 'cue_stop', 'cue_back_to_arrangement']);
  const HX = {
    S: {
      session: {
        name: 'BtaTest', path: '/tmp/bta-test', bpm: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 32,
        tracks: [
          { id: 't1', name: 'Drums', kind: 'audio', real: true, clips: [] },
          { id: 't2', name: 'Bass', kind: 'audio', real: true, clips: [] },
        ],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: true, rec: false, sessionRec: false, beat: 4, anchorBeat: 4, anchorT: 1000 },
    engineSessionPath: '/tmp/bta-test',
    enginePid: 88001,
    mcp: {
      connected: true,
      has: (n) => tools.has(n),
      call: async (name, args) => {
        calls.push({ name, args });
        if (opts.rejectTrackIdOnBta && name === 'cue_back_to_arrangement' && args && args.track_id != null) {
          throw new Error('unknown parameter track_id');
        }
        return { ok: true };
      },
    },
    tabLeader: {
      id: opts.tabId || 'tab-a',
      isLeader: () => true,
      broadcast: (msg) => broadcasts.push(msg),
    },
    $: (sel) => (sel === '#btnBackToArr' ? btnBta : null),
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => {
      if (ev === 'back-to-arrangement') btaEvents.push(d);
      (bus[ev] || []).forEach((fn) => fn(d));
    },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    toast: () => {}, log: () => {},
  };
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, performance: { now: () => 1000 },
    setTimeout: () => 1, clearTimeout: () => {},
    localStorage: {
      get length() { return Object.keys(storage).length; },
      key: (i) => Object.keys(storage)[i] || null,
      getItem: (k) => (k in storage ? storage[k] : null),
      setItem: (k, v) => { storage[k] = String(v); },
      removeItem: (k) => { delete storage[k]; },
    },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return { HX, calls, btaEvents, broadcasts, btnBta };
}

(async () => {
  /* A: Engine with cue_back_to_arrangement supporting optional track_id */
  const envA = bootEnv({ tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_back_to_arrangement'] });
  const envAFollower = bootEnv({ tabId: 'tab-b', tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_back_to_arrangement'] });
  const bothSnap = {
    sample: 96000, sampleRate: 48000, rolling: true, scenes: 8,
    sessionDiffersFromArrangement: true,
    tracks: [
      { trackId: 't1', name: 'Drums', dataType: 'audio', playingSlot: 0, leftArrangement: true, cueOverridesDisk: true,
        slots: [{ slot: 0, name: 'Beat', state: 'running', quantize: 'bar', lengthSeconds: 2.0 }] },
      { trackId: 't2', name: 'Bass', dataType: 'audio', playingSlot: 0, leftArrangement: true, cueOverridesDisk: true,
        slots: [{ slot: 0, name: 'Sub', state: 'running', quantize: 'bar', lengthSeconds: 2.0 }] },
    ],
  };
  envA.HX.cues.apply(bothSnap, envA.HX.cues._seq());
  envAFollower.HX.cues.apply(bothSnap, envAFollower.HX.cues._seq());
  const beforeBoth = {
    t1: typeof envA.HX.cues.isTrackOverridden === 'function' ? envA.HX.cues.isTrackOverridden('t1') : null,
    t2: typeof envA.HX.cues.isTrackOverridden === 'function' ? envA.HX.cues.isTrackOverridden('t2') : null,
    globalOn: envA.btnBta.classList.contains('on'),
  };
  const staleSeq = envA.HX.cues._seq();
  await envA.HX.backToArrangement('t1');
  /* Stale poll from before per-track BTA must NOT re-override t1 */
  envA.HX.cues.apply(bothSnap, staleSeq);
  const afterT1 = {
    t1: typeof envA.HX.cues.isTrackOverridden === 'function' ? envA.HX.cues.isTrackOverridden('t1') : null,
    t2: typeof envA.HX.cues.isTrackOverridden === 'function' ? envA.HX.cues.isTrackOverridden('t2') : null,
    globalOn: envA.btnBta.classList.contains('on'),
    calls: envA.calls.slice(),
    events: envA.btaEvents.slice(),
    broadcasts: envA.broadcasts.slice(),
  };
  /* Replay broadcast into follower tab */
  const syncMsg = envA.broadcasts.find((m) => m && m.type === 'bta-sync' && m.op === 'clear-track');
  if (syncMsg) envAFollower.HX.emit('bta-sync', syncMsg);
  const followerAfter = {
    t1: typeof envAFollower.HX.cues.isTrackOverridden === 'function' ? envAFollower.HX.cues.isTrackOverridden('t1') : null,
    t2: typeof envAFollower.HX.cues.isTrackOverridden === 'function' ? envAFollower.HX.cues.isTrackOverridden('t2') : null,
    globalOn: envAFollower.btnBta.classList.contains('on'),
    events: envAFollower.btaEvents.slice(),
  };
  /* Global BTA still clears all tracks and emits without trackId */
  await envA.HX.backToArrangement();
  const afterGlobal = {
    t1: typeof envA.HX.cues.isTrackOverridden === 'function' ? envA.HX.cues.isTrackOverridden('t1') : null,
    t2: typeof envA.HX.cues.isTrackOverridden === 'function' ? envA.HX.cues.isTrackOverridden('t2') : null,
    globalOn: envA.btnBta.classList.contains('on'),
    lastCall: envA.calls[envA.calls.length - 1],
    lastEvent: envA.btaEvents[envA.btaEvents.length - 1],
  };

  /* B: Engine 0.5.0 without cue_back_to_arrangement -> graceful fallback to cue_stop({track_id, now:true}) */
  const envB = bootEnv({ tools: ['cue_list', 'cue_launch', 'cue_stop'] });
  envB.HX.cues.apply(bothSnap, envB.HX.cues._seq());
  await envB.HX.backToArrangement('t1');
  const afterFallbackNoTool = {
    t1: typeof envB.HX.cues.isTrackOverridden === 'function' ? envB.HX.cues.isTrackOverridden('t1') : null,
    t2: typeof envB.HX.cues.isTrackOverridden === 'function' ? envB.HX.cues.isTrackOverridden('t2') : null,
    globalOn: envB.btnBta.classList.contains('on'),
    calls: envB.calls.slice(),
    events: envB.btaEvents.slice(),
  };

  /* C: Engine where cue_back_to_arrangement rejects track_id -> graceful fallback to cue_stop({track_id, now:true}) */
  const envC = bootEnv({ tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_back_to_arrangement'], rejectTrackIdOnBta: true });
  envC.HX.cues.apply(bothSnap, envC.HX.cues._seq());
  await envC.HX.backToArrangement('t1');
  const afterFallbackReject = {
    t1: typeof envC.HX.cues.isTrackOverridden === 'function' ? envC.HX.cues.isTrackOverridden('t1') : null,
    t2: typeof envC.HX.cues.isTrackOverridden === 'function' ? envC.HX.cues.isTrackOverridden('t2') : null,
    calls: envC.calls.slice(),
  };

  console.log(JSON.stringify({ beforeBoth, afterT1, followerAfter, afterGlobal, afterFallbackNoTool, afterFallbackReject }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        # Scenario A
        self.assertTrue(r["beforeBoth"]["t1"])
        self.assertTrue(r["beforeBoth"]["t2"])
        self.assertTrue(r["beforeBoth"]["globalOn"])
        self.assertFalse(r["afterT1"]["t1"], r["afterT1"])
        self.assertTrue(r["afterT1"]["t2"], r["afterT1"])
        self.assertTrue(r["afterT1"]["globalOn"], r["afterT1"])
        self.assertEqual(r["afterT1"]["calls"], [{"name": "cue_back_to_arrangement", "args": {"track_id": "t1"}}])
        self.assertEqual(r["afterT1"]["events"][0].get("trackId"), "t1")
        # Follower tab sync
        self.assertFalse(r["followerAfter"]["t1"])
        self.assertTrue(r["followerAfter"]["t2"])
        self.assertTrue(r["followerAfter"]["globalOn"])
        self.assertEqual(r["followerAfter"]["events"][0].get("trackId"), "t1")
        self.assertTrue(r["followerAfter"]["events"][0].get("fromSync"))
        # Global BTA
        self.assertFalse(r["afterGlobal"]["t1"])
        self.assertFalse(r["afterGlobal"]["t2"])
        self.assertFalse(r["afterGlobal"]["globalOn"])
        self.assertEqual(r["afterGlobal"]["lastCall"], {"name": "cue_back_to_arrangement", "args": {}})
        self.assertNotIn("trackId", r["afterGlobal"]["lastEvent"])
        # Scenario B: Engine 0.5.0 fallback
        self.assertFalse(r["afterFallbackNoTool"]["t1"])
        self.assertTrue(r["afterFallbackNoTool"]["t2"])
        self.assertTrue(r["afterFallbackNoTool"]["globalOn"])
        self.assertEqual(r["afterFallbackNoTool"]["calls"], [{"name": "cue_stop", "args": {"track_id": "t1", "now": True}}])
        self.assertEqual(r["afterFallbackNoTool"]["events"][0].get("trackId"), "t1")
        # Scenario C: Rejected track_id fallback
        self.assertFalse(r["afterFallbackReject"]["t1"])
        self.assertTrue(r["afterFallbackReject"]["t2"])
        self.assertEqual(
            r["afterFallbackReject"]["calls"],
            [
                {"name": "cue_back_to_arrangement", "args": {"track_id": "t1"}},
                {"name": "cue_stop", "args": {"track_id": "t1", "now": True}},
            ],
        )

    def test_r6_2_arrange_header_per_track_bta_button_keyboard_contrast_and_wiki(self):
        """R6-2: Arrangement track headers render a keyboard-reachable per-track Back to Arrangement
        button that lights when overridden, calls HX.backToArrangement(trackId) on click, meets
        WCAG 3:1 contrast in every theme in app.css, and is documented in 18-daw.html."""
        import re

        arrange_src = (ROOT / "js/arrange.js").read_text(encoding="utf-8")
        self.assertIn("button.tog.bta", arrange_src)
        self.assertIn("data-track-bta", arrange_src)
        self.assertIn("HX.backToArrangement(t.id)", arrange_src)
        self.assertIn("isTrackOverridden", arrange_src)
        # Keyboard reachability: native <button type="button"> with aria-label and aria-pressed
        bta_block = re.search(r"r\.bta\s*=\s*h\('button\.tog\.bta',\s*\{([\s\S]*?)\},\s*'▤'\)", arrange_src)
        self.assertIsNotNone(bta_block)
        self.assertIn("type: 'button'", bta_block.group(1))
        self.assertIn("'aria-label'", bta_block.group(1))
        self.assertIn("'aria-pressed'", bta_block.group(1))
        self.assertIn("onclick:", bta_block.group(1))

        # Verify every theme in app.css meets WCAG >= 3:1 contrast for .tog.bta.on
        css = (ROOT / "css/app.css").read_text(encoding="utf-8")
        self.assertIn(".tog.bta.on", css)
        self.assertIn(".tog.bta:focus-visible", css)

        def hex_to_rgb(h):
            h = h.strip().lstrip("#")
            if len(h) == 3:
                h = "".join(c * 2 for c in h)
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

        def rel_lum(rgb):
            def f(c):
                c /= 255.0
                return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            r, g, b = rgb
            return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)

        def contrast(h1, h2):
            l1, l2 = rel_lum(hex_to_rgb(h1)), rel_lum(hex_to_rgb(h2))
            lo, hi = min(l1, l2), max(l1, l2)
            return (hi + 0.05) / (lo + 0.05)

        themes = {}
        for m in re.finditer(r'(?::root,\s*)?\[data-theme="([^"]+)"\]\s*\{([^}]*)\}', css):
            tname = m.group(1)
            if tname not in themes:
                themes[tname] = dict(re.findall(r'(--[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})', m.group(2)))
        self.assertGreaterEqual(len(themes), 12)

        overrides = {}
        for tkey in ("session-classic", "session-mid-dark"):
            ov = re.search(rf'\[data-theme="{tkey}"\]\s+\.tog\.bta\.on\s*\{{([^}}]*)\}}', css)
            self.assertIsNotNone(ov, f"{tkey} must override .tog.bta.on for >=3:1 contrast across all schemes")
            bg_m = re.search(r'background\s*:\s*(#[0-9a-fA-F]{3,6})', ov.group(1))
            fg_m = re.search(r'(?<!-)color\s*:\s*(#[0-9a-fA-F]{3,6})', ov.group(1))
            self.assertIsNotNone(bg_m)
            self.assertIsNotNone(fg_m)
            overrides[tkey] = (bg_m.group(1), fg_m.group(1))

        for tname, v in themes.items():
            bg, fg = overrides.get(tname, (v["--acc"], v["--acc-ink"]))
            self.assertGreaterEqual(contrast(bg, fg), 3.0, f"{tname}: glyph contrast {bg} vs {fg}")
            self.assertGreaterEqual(contrast(bg, v["--bg1"]), 3.0, f"{tname}: button vs bg1 {bg} vs {v['--bg1']}")
            self.assertGreaterEqual(contrast(bg, v["--bg2"]), 3.0, f"{tname}: button vs bg2 {bg} vs {v['--bg2']}")

        # Wiki updated in the same commit
        wiki = (ROOT.parent / "wiki/articles/18-daw.html").read_text(encoding="utf-8")
        self.assertRegex(wiki, r"Back to Arrangement[^<]{0,260}track header")

    def test_r7_1_grid_edit_hook_preserves_local_content_and_feeds_live_playback_to_arr_rec(self):
        """R7-1: When HX.gridEditActive() is present and inFlight or gen changed during a cue_list
        poll, cues.js preserves local slot content/props (filled/empty, source, name, quantize,
        launchStyle, legato, follow) while applying live engine playingSlot/state/queued/position/
        positionFraction/rolling/sample, and always feeds real engine playing state to
        trackArrRecordingFromCues."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = %s;

function makeClassList() {
  const s = new Set();
  return {
    add: (c) => s.add(c),
    remove: (c) => s.delete(c),
    toggle: (c, f) => { if (f === undefined) { if (s.has(c)) s.delete(c); else s.add(c); } else if (f) s.add(c); else s.delete(c); },
    contains: (c) => s.has(c),
  };
}

let nowMs = 1000;
let gridState = { gen: 1, inFlight: false };
let pendingCueListResolve = null;
let cueListQueue = [];
const captures = [];
let nextRegionId = 1;
const events = [];
let scheduledPoll = null;
const bus = {};

const HX = {
  S: {
    session: {
      name: 'R71Test', path: '/tmp/r71', tempo: 120, bpm: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 32,
      tracks: [{ id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] }],
      returns: [], master: { id: 'm', name: 'Master', isMaster: true },
    },
    ui: { view: 'session', backToArr: false },
    history: [], future: [], launched: {},
  },
  T: { playing: false, rec: false, sessionRec: false, beat: 0, anchorBeat: 0, anchorT: 1000 },
  engineSessionPath: '/tmp/r71',
  enginePid: 71001,
  gridEditActive: () => ({ gen: gridState.gen, inFlight: gridState.inFlight }),
  mcp: {
    connected: true,
    has: (n) => ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample', 'cue_capture_to_arrangement', 'region_resize_samples', 'session_undo', 'session_redo'].includes(n),
    call: async (name, args) => {
      if (name === 'cue_list') {
        if (cueListQueue.length) {
          const item = cueListQueue.shift();
          if (item.deferred) {
            return await new Promise((resolve) => { pendingCueListResolve = () => resolve(item.res); });
          }
          return item.res;
        }
        return { sample: 0, sampleRate: 48000, rolling: false, scenes: 8, tracks: [] };
      }
      if (name === 'transport_play') return { ok: true, sample: Math.round(((nowMs - 1000) / 1000) * 48000) };
      if (name === 'transport_stop') return { ok: true, sample: Math.round(((nowMs - 1000) / 1000) * 48000) };
      if (name === 'transport_locate_sample') return { ok: true, sample: args.sample || 0 };
      if (name === 'cue_launch') return { ok: true };
      if (name === 'cue_stop') return { ok: true };
      if (name === 'cue_capture_to_arrangement') {
        const id = 'r' + (nextRegionId++);
        captures.push({ id, track_id: args.track_id, slot: args.slot, at_sample: args.at_sample, end_sample: args.at_sample + 192000 });
        return { ok: true, regionId: id, lengthSamples: 192000 };
      }
      if (name === 'region_resize_samples') {
        const rid = args.region_id || args.regionId;
        const c = captures.find((x) => x.id === rid);
        if (c) {
          const s = args.start_sample != null ? args.start_sample : args.startSample;
          const e = args.end_sample != null ? args.end_sample : args.endSample;
          if (s != null) c.at_sample = s;
          if (e != null) c.end_sample = e;
        }
        return { ok: true };
      }
      return { ok: true };
    },
  },
  tabLeader: { id: 'tab-r71', isLeader: () => true, claim: () => true, broadcast: () => {} },
  $: () => null,
  on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
  emit: (ev, d) => { events.push(ev); (bus[ev] || []).forEach((fn) => fn(d)); },
  track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
  pos: () => HX.T.beat,
  serial: (fn) => fn(),
  toast: () => {}, log: () => {},
  play: async () => { HX.T.playing = true; HX.T.anchorBeat = HX.T.beat; HX.T.anchorT = nowMs; return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) }; },
  stop: async () => {
    const endBeat = ((nowMs - 1000) / 1000) * 2;
    const endSample = Math.round(((nowMs - 1000) / 1000) * 48000);
    HX.T.beat = endBeat;
    HX.T.playing = false;
    HX.cues.captureStopForArrRec(endBeat);
    await HX.cues.flushArrangementRec();
    return { ok: true, sample: endSample };
  },
};

const ctx = vm.createContext({
  window: null, document: { getElementById: () => null, querySelector: () => null },
  HX, performance: { now: () => nowMs },
  setTimeout: (fn) => { scheduledPoll = fn; return 1; },
  clearTimeout: () => {},
  localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
  console,
});
ctx.window = ctx;
vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);

async function runPollWith(res, deferred = false) {
  cueListQueue.push({ res, deferred });
  const fn = scheduledPoll;
  scheduledPoll = null;
  const p = fn();
  if (!deferred) await p;
  return p;
}

(async () => {
  /* Initial engine state with slots 0, 1, 2 */
  await runPollWith({
    sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Old A', source: '/a.wav', regionId: 'regA', state: 'stopped', quantize: 'bar', launchStyle: 'trigger', legato: false, followAction: 'none', lengthSeconds: 4.0, beats: 8 },
      { slot: 1, name: 'Loop B', source: '/b.wav', regionId: 'regB', state: 'stopped', quantize: 'none', launchStyle: 'trigger', legato: false, followAction: 'again', lengthSeconds: 4.0, beats: 8 },
      { slot: 2, name: 'ToDelete', source: '/c.wav', regionId: 'regC', state: 'stopped', quantize: 'bar', launchStyle: 'trigger', legato: false, followAction: 'none', lengthSeconds: 2.0, beats: 4 },
    ] }],
  });

  /* Simulate optimistic local grid edit in flight: edit slot 0 props, delete slot 2, add slot 3 */
  gridState = { gen: 2, inFlight: true };
  const localSlots = HX.cues.tracks['23271'].slots;
  localSlots[0] = Object.assign({}, localSlots[0], {
    name: 'Edited A', source: '/a_new.wav', quantize: 'none', launchStyle: 'gate', legato: true, followAction: 'next',
  });
  delete localSlots[2];
  localSlots[3] = { slot: 3, name: 'Inserted D', source: '/d.wav', state: 'stopped', quantize: 'eighth', launchStyle: 'toggle', legato: false, followAction: 'none' };

  events.length = 0;
  /* Stale engine poll returns OLD content/props (Old A, slot 2 still present, slot 3 missing)
     AND LIVE playback state (playingSlot: 1 running at 0.35, sample: 48000, rolling: true) */
  await runPollWith({
    sample: 48000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: 1, slots: [
      { slot: 0, name: 'Old A', source: '/a.wav', regionId: 'regA', state: 'stopped', queued: true, quantize: 'bar', launchStyle: 'trigger', legato: false, followAction: 'none', lengthSeconds: 4.0, beats: 8 },
      { slot: 1, name: 'Loop B', source: '/b.wav', regionId: 'regB', state: 'running', queued: false, position: 16800, positionFraction: 0.35, quantize: 'none', launchStyle: 'trigger', legato: false, followAction: 'again', lengthSeconds: 4.0, beats: 8 },
      { slot: 2, name: 'ToDelete', source: '/c.wav', regionId: 'regC', state: 'stopped', quantize: 'bar', launchStyle: 'trigger', legato: false, followAction: 'none', lengthSeconds: 2.0, beats: 4 },
    ] }],
  });

  const duringInFlight = {
    playingSlot: HX.cues.tracks['23271'].playingSlot,
    rolling: HX.cues.rolling,
    sample: HX.cues.sample,
    slot0: Object.assign({}, HX.cues.tracks['23271'].slots[0]),
    slot1: Object.assign({}, HX.cues.tracks['23271'].slots[1]),
    hasSlot2: Object.prototype.hasOwnProperty.call(HX.cues.tracks['23271'].slots, 2),
    hasSlot3: Object.prototype.hasOwnProperty.call(HX.cues.tracks['23271'].slots, 3),
    slot3Name: HX.cues.tracks['23271'].slots[3] && HX.cues.tracks['23271'].slots[3].name,
    emittedStructure: events.includes('cues-structure'),
    emittedCues: events.includes('cues'),
  };

  /* Now test gen changing mid-poll while inFlight is false at both start and end */
  gridState = { gen: 3, inFlight: false };
  const midPollP = runPollWith({
    sample: 60000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Old A', source: '/a.wav', state: 'running', position: 12000, positionFraction: 0.25, quantize: 'bar', launchStyle: 'trigger', legato: false, followAction: 'none', lengthSeconds: 4.0, beats: 8 },
      { slot: 1, name: 'Loop B', source: '/b.wav', state: 'stopped', quantize: 'none', launchStyle: 'trigger', legato: false, followAction: 'again', lengthSeconds: 4.0, beats: 8 },
    ] }],
  }, true);
  /* Gen bumps while poll is in flight; local slot 0 renamed to 'Gen4 A' */
  gridState = { gen: 4, inFlight: false };
  HX.cues.tracks['23271'].slots[0].name = 'Gen4 A';
  pendingCueListResolve();
  await midPollP;

  const afterGenBump = {
    playingSlot: HX.cues.tracks['23271'].playingSlot,
    sample: HX.cues.sample,
    slot0Name: HX.cues.tracks['23271'].slots[0].name,
    slot0State: HX.cues.tracks['23271'].slots[0].state,
    slot0Frac: HX.cues.tracks['23271'].slots[0].positionFraction,
  };

  /* R7-1 Arrangement Record handover during a long (>1s) in-flight grid edit */
  HX.cues.tracks['23271'].slots[0].quantize = 'none';
  HX.cues.tracks['23271'].slots[1].quantize = 'none';
  gridState = { gen: 5, inFlight: false };
  nowMs = 1000;
  HX.T.beat = 0; HX.T.playing = false; HX.T.rec = true;
  await HX.launch('23271', 0);
  nowMs = 1300;
  await runPollWith({
    sample: 14400, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gen4 A', state: 'running', quantize: 'none', lengthSeconds: 4.0, beats: 8, positionFraction: 14400 / 192000, followAction: 'again' },
      { slot: 1, name: 'Loop B', state: 'stopped', quantize: 'none', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
    ] }],
  });

  /* Begin a long grid edit while handing over slot 0 -> slot 1 at 0.6s (28800 samples) */
  gridState = { gen: 6, inFlight: true };
  nowMs = 1600;
  HX.T.beat = 1.2;
  await HX.launch('23271', 1);
  /* Engine confirms slot 1 running at 0.8s and 1.3s (beyond 500ms outgoingHandover) while edit is STILL in flight */
  nowMs = 1800;
  await runPollWith({
    sample: 38400, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: 1, slots: [
      { slot: 0, name: 'Old A', state: 'stopped', quantize: 'none', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
      { slot: 1, name: 'Loop B', state: 'running', quantize: 'none', lengthSeconds: 4.0, beats: 8, positionFraction: (38400 - 28800) / 192000, followAction: 'again' },
    ] }],
  });
  nowMs = 2300;
  await runPollWith({
    sample: 62400, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: 1, slots: [
      { slot: 0, name: 'Old A', state: 'stopped', quantize: 'none', lengthSeconds: 4.0, beats: 8, followAction: 'again' },
      { slot: 1, name: 'Loop B', state: 'running', quantize: 'none', lengthSeconds: 4.0, beats: 8, positionFraction: (62400 - 28800) / 192000, followAction: 'again' },
    ] }],
  });
  nowMs = 2600;
  await HX.stop();

  console.log(JSON.stringify({ duringInFlight, afterGenBump, captures }));
})();
""" % json.dumps(str(ROOT))
        r = _run_node(script)
        d = r["duringInFlight"]
        self.assertEqual(d["playingSlot"], 1)
        self.assertTrue(d["rolling"])
        self.assertEqual(d["sample"], 48000)
        # Slot 0 kept all local content & props while taking live queued state
        self.assertEqual(d["slot0"]["name"], "Edited A")
        self.assertEqual(d["slot0"]["source"], "/a_new.wav")
        self.assertEqual(d["slot0"]["quantize"], "none")
        self.assertEqual(d["slot0"]["launchStyle"], "gate")
        self.assertTrue(d["slot0"]["legato"])
        self.assertEqual(d["slot0"]["followAction"], "next")
        self.assertTrue(d["slot0"]["queued"])
        # Slot 1 got live engine playback state
        self.assertEqual(d["slot1"]["state"], "running")
        self.assertEqual(d["slot1"]["position"], 16800)
        self.assertAlmostEqual(d["slot1"]["positionFraction"], 0.35)
        # Local deletions/insertions preserved
        self.assertFalse(d["hasSlot2"])
        self.assertTrue(d["hasSlot3"])
        self.assertEqual(d["slot3Name"], "Inserted D")
        self.assertTrue(d["emittedCues"])

        # Gen changed mid-poll also preserved local props while applying live playback
        g = r["afterGenBump"]
        self.assertEqual(g["playingSlot"], 0)
        self.assertEqual(g["sample"], 60000)
        self.assertEqual(g["slot0Name"], "Gen4 A")
        self.assertEqual(g["slot0State"], "running")
        self.assertAlmostEqual(g["slot0Frac"], 0.25)

        # Arrangement Record handover during in-flight grid edit wrote exactly 2 non-overlapping regions
        caps = sorted(r["captures"], key=lambda c: (c["at_sample"], c["slot"]))
        self.assertEqual(len(caps), 2, caps)
        self.assertEqual(caps[0]["slot"], 0)
        self.assertEqual(caps[1]["slot"], 1)
        self.assertEqual(caps[0]["at_sample"], 0)
        self.assertEqual(caps[0]["end_sample"], 28800)
        self.assertEqual(caps[1]["at_sample"], 28800)
        self.assertEqual(caps[1]["end_sample"], 76800)
        self.assertLessEqual(caps[0]["end_sample"], caps[1]["at_sample"])

    def test_r7_6_none_quantize_handover_20_consecutive_trials_no_overlap(self):
        """R7-6: The stop branch in trackArrRecordingFromCues must guard against !launchPending
        (and settling handovers) so a transient playingSlot:-1 poll during None-quantize handover
        cannot close the newly opened record and cause overlapping regions across 20/20 trials."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

let nowMs = 1000;
let launchResolver = null;
let deferNextLaunch = false;
let captures = [];
let nextRegionId = 1;
const bus = {};

const HX = {
  S: {
    session: {
      name: 'R76Test', path: '/tmp/r76', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 64,
      tracks: [{ id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] }],
      returns: [], master: { id: 'm', name: 'Master', isMaster: true },
    },
    ui: { view: 'session', backToArr: false },
    history: [], future: [], launched: {},
  },
  T: { playing: false, rec: false, sessionRec: false, beat: 0, anchorBeat: 0, anchorT: 1000 },
  engineSessionPath: '/tmp/r76',
  enginePid: 76001,
  mcp: {
    connected: true,
    has: (n) => ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample', 'cue_capture_to_arrangement', 'region_resize_samples', 'session_undo', 'session_redo'].includes(n),
    call: async (name, args) => {
      if (name === 'cue_launch') {
        if (deferNextLaunch) {
          deferNextLaunch = false;
          await new Promise((resolve) => { launchResolver = resolve; });
        }
        return { ok: true };
      }
      if (name === 'cue_stop') return { ok: true };
      if (name === 'transport_play') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
      if (name === 'transport_stop') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
      if (name === 'transport_locate_sample') return { ok: true, sample: args.sample || 0 };
      if (name === 'cue_capture_to_arrangement') {
        const id = 'r' + (nextRegionId++);
        captures.push({ id, track_id: args.track_id, slot: args.slot, at_sample: args.at_sample, end_sample: args.at_sample + 192000 });
        return { ok: true, regionId: id, lengthSamples: 192000 };
      }
      if (name === 'region_resize_samples') {
        const rid = args.region_id || args.regionId;
        const c = captures.find((x) => x.id === rid);
        if (c) {
          const s = args.start_sample != null ? args.start_sample : args.startSample;
          const e = args.end_sample != null ? args.end_sample : args.endSample;
          if (s != null) c.at_sample = s;
          if (e != null) c.end_sample = e;
        }
        return { ok: true };
      }
      return { ok: true };
    },
  },
  tabLeader: { id: 'tab-r76', isLeader: () => true, claim: () => true, broadcast: () => {} },
  $: () => null,
  on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
  emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
  track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
  pos: () => HX.T.beat,
  serial: (fn) => fn(),
  toast: () => {}, log: () => {},
  play: async () => { HX.T.playing = true; HX.T.anchorBeat = HX.T.beat; HX.T.anchorT = nowMs; return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) }; },
  stop: async () => {
    const endBeat = HX.T.beat;
    HX.T.playing = false;
    HX.cues.captureStopForArrRec(endBeat);
    await HX.cues.flushArrangementRec();
    return { ok: true, sample: Math.round((endBeat / 2) * 48000) };
  },
};

const ctx = vm.createContext({
  window: null, document: { getElementById: () => null, querySelector: () => null },
  HX, performance: { now: () => nowMs },
  setTimeout: () => 1, clearTimeout: () => {},
  localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
  console,
});
ctx.window = ctx;
vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);

const makeSnap = (sample, rolling, playingSlot, startSample = 0) => ({
  sample, sampleRate: 48000, rolling, scenes: 8,
  tracks: [{
    trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot,
    slots: [
      { slot: 0, name: 'Loop A', state: playingSlot === 0 ? 'running' : 'stopped', quantize: 'none', lengthSeconds: 4.0, beats: 8,
        positionFraction: playingSlot === 0 ? Math.max(0, (sample - startSample) / 192000) : 0, followAction: 'again' },
      { slot: 1, name: 'Loop B', state: playingSlot === 1 ? 'running' : 'stopped', quantize: 'none', lengthSeconds: 4.0, beats: 8,
        positionFraction: playingSlot === 1 ? Math.max(0, (sample - startSample) / 192000) : 0, followAction: 'again' },
    ],
  }],
});

(async () => {
  const trialResults = [];
  for (let trial = 0; trial < 20; trial++) {
    captures = [];
    const baseBeat = trial * 8;
    const baseSample = Math.round((baseBeat / 2) * 48000);
    const handoverOffsetSamples = 24000 + (trial % 5) * 2400; // 0.50s .. 0.70s
    const stopOffsetSamples = handoverOffsetSamples + 38400;  // +0.80s after handover
    const handoverSample = baseSample + handoverOffsetSamples;
    const stopSample = baseSample + stopOffsetSamples;

    HX.T.playing = false;
    HX.T.rec = true;
    HX.T.beat = baseBeat;
    HX.cues.apply(makeSnap(baseSample, false, -1, baseSample), HX.cues._seq(), HX.cues._launchGen().doneGen);

    /* Launch slot 0 (None quantize) */
    await HX.launch('23271', 0);
    const midS0 = baseSample + 12000;
    HX.T.beat = (midS0 / 48000) * 2;
    HX.cues.apply(makeSnap(midS0, true, 0, baseSample), HX.cues._seq(), HX.cues._launchGen().doneGen);

    /* Hand over to slot 1 (None quantize) with transient playingSlot:-1 poll while launchPending */
    const preSeq = HX.cues._seq();
    const preGen = HX.cues._launchGen().doneGen;
    HX.T.beat = (handoverSample / 48000) * 2;
    deferNextLaunch = true;
    const launchP = HX.launch('23271', 1);

    /* Transient playingSlot:-1 poll arrives while launch is in flight */
    HX.cues.apply(makeSnap(handoverSample + 1200, true, -1, baseSample), preSeq, preGen);
    /* Stale pre-switch playingSlot:0 poll arrives while launch is still in flight */
    HX.cues.apply(makeSnap(handoverSample + 2400, true, 0, baseSample), preSeq, preGen);

    if (launchResolver) { const fn = launchResolver; launchResolver = null; fn(); }
    await launchP;

    /* On every odd trial, also inject a post-RPC transient playingSlot:-1 poll before the engine confirms slot 1 */
    if (trial % 2 === 1) {
      HX.cues.apply(makeSnap(handoverSample + 3600, true, -1, baseSample), HX.cues._seq(), HX.cues._launchGen().doneGen);
    }

    /* Engine confirms slot 1 running, then Stop */
    const midS1 = handoverSample + 14400;
    HX.T.beat = (midS1 / 48000) * 2;
    HX.cues.apply(makeSnap(midS1, true, 1, handoverSample), HX.cues._seq(), HX.cues._launchGen().doneGen);

    HX.T.beat = (stopSample / 48000) * 2;
    await HX.stop();

    const sorted = captures.slice().sort((a, b) => a.at_sample - b.at_sample || a.slot - b.slot);
    trialResults.push({
      trial,
      count: sorted.length,
      slots: sorted.map((c) => c.slot),
      gap: sorted.length === 2 ? (sorted[1].at_sample - sorted[0].end_sample) : null,
      expectedHandover: handoverSample,
      expectedStop: stopSample,
      caps: sorted,
    });
  }
  console.log(JSON.stringify({ trialResults }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        self.assertEqual(len(r["trialResults"]), 20)
        for tr in r["trialResults"]:
            self.assertEqual(tr["count"], 2, f"trial {tr['trial']}: {tr['caps']}")
            self.assertEqual(tr["slots"], [0, 1], f"trial {tr['trial']}: {tr['caps']}")
            self.assertGreaterEqual(tr["gap"], 0, f"trial {tr['trial']} overlap: {tr['caps']}")
            self.assertEqual(tr["gap"], 0, f"trial {tr['trial']} non-contiguous: {tr['caps']}")
            self.assertEqual(tr["caps"][0]["end_sample"], tr["expectedHandover"])
            self.assertEqual(tr["caps"][1]["at_sample"], tr["expectedHandover"])
            self.assertEqual(tr["caps"][1]["end_sample"], tr["expectedStop"])

    def test_r7_5_two_tab_per_track_bta_broadcasts_after_rpc_and_ignores_pre_broadcast_polls(self):
        """R7-5: Per-track Back to Arrangement broadcasts 'clear-track' (carrying seq & time) ONLY
        after cue_stop or cue_back_to_arrangement resolves, and the receiving tab ignores any
        cue_list poll started before that broadcast for that track so it never re-adds the override."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeClassList() {
  const s = new Set();
  return {
    add: (c) => s.add(c),
    remove: (c) => s.delete(c),
    toggle: (c, f) => { if (f === undefined) { if (s.has(c)) s.delete(c); else s.add(c); } else if (f) s.add(c); else s.delete(c); },
    contains: (c) => s.has(c),
  };
}
function makeBtn(id) {
  const attrs = {};
  return { id, classList: makeClassList(), setAttribute: (k, v) => { attrs[k] = String(v); }, getAttribute: (k) => attrs[k] || null };
}

function makeTab(opts) {
  const bus = {};
  const broadcasts = [];
  const btnBta = makeBtn('btnBackToArr');
  const storage = opts.sharedStorage;
  const tools = new Set(opts.tools);
  let scheduledPoll = null;
  let pendingPollResolve = null;
  let nextPollResponse = null;
  let deferPoll = false;
  let rpcResolve = null;
  const HX = {
    S: {
      session: {
        name: 'R75Test', path: '/tmp/r75', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 32,
        tracks: [
          { id: '130', name: 'Drums', kind: 'midi', real: true, clips: [] },
          { id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] },
        ],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: true, rec: false, sessionRec: false, beat: 4, anchorBeat: 4, anchorT: 1000 },
    engineSessionPath: '/tmp/r75',
    enginePid: 75001,
    mcp: {
      connected: true,
      has: (n) => tools.has(n),
      call: async (name, args) => {
        if (name === 'cue_list') {
          const snap = nextPollResponse;
          if (deferPoll) {
            deferPoll = false;
            return await new Promise((resolve) => { pendingPollResolve = () => resolve(snap); });
          }
          return snap;
        }
        if ((name === 'cue_stop' || name === 'cue_back_to_arrangement') && opts.deferRpc) {
          return await new Promise((resolve) => { rpcResolve = () => resolve({ ok: true }); });
        }
        return { ok: true };
      },
    },
    tabLeader: {
      id: opts.tabId,
      isLeader: () => opts.isLeader,
      broadcast: (msg) => broadcasts.push(msg),
    },
    $: (sel) => (sel === '#btnBackToArr' ? btnBta : null),
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    toast: () => {}, log: () => {},
  };
  const DateProxy = Object.assign(function (...a) { return new Date(...a); }, { now: () => opts.clock() });
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, Date: DateProxy, performance: { now: () => opts.clock() },
    setTimeout: (fn) => { scheduledPoll = fn; return 1; },
    clearTimeout: () => {},
    localStorage: {
      get length() { return Object.keys(storage).length; },
      key: (i) => Object.keys(storage)[i] || null,
      getItem: (k) => (k in storage ? storage[k] : null),
      setItem: (k, v) => { storage[k] = String(v); },
      removeItem: (k) => { delete storage[k]; },
    },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return {
    HX, broadcasts, btnBta,
    resolveRpc: () => { if (rpcResolve) { const fn = rpcResolve; rpcResolve = null; fn(); } },
    startPoll: (snap, defer) => {
      nextPollResponse = snap;
      deferPoll = !!defer;
      const fn = scheduledPoll;
      scheduledPoll = null;
      return fn();
    },
    resolvePoll: () => { if (pendingPollResolve) { const fn = pendingPollResolve; pendingPollResolve = null; fn(); } },
  };
}

const bothPlaying = {
  sample: 96000, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [
    { trackId: '130', name: 'Drums', dataType: 'midi', playingSlot: 0,
      slots: [{ slot: 0, name: 'Beat', state: 'running', quantize: 'bar', lengthSeconds: 2.0 }] },
    { trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: 0,
      slots: [{ slot: 0, name: 'Loop', state: 'running', quantize: 'bar', lengthSeconds: 2.0 }] },
  ],
};
const only130Playing = {
  sample: 108000, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [
    { trackId: '130', name: 'Drums', dataType: 'midi', playingSlot: 0,
      slots: [{ slot: 0, name: 'Beat', state: 'running', quantize: 'bar', lengthSeconds: 2.0 }] },
    { trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: -1,
      slots: [{ slot: 0, name: 'Loop', state: 'stopped', quantize: 'bar', lengthSeconds: 2.0 }] },
  ],
};

async function runScenario(tools) {
  let now = 5000;
  const sharedStorage = {};
  const tab1 = makeTab({ tabId: 'tab-1', isLeader: true, tools, deferRpc: true, sharedStorage, clock: () => now });
  const tab2 = makeTab({ tabId: 'tab-2', isLeader: false, tools, deferRpc: false, sharedStorage, clock: () => now });

  await tab1.startPoll(bothPlaying, false);
  await tab2.startPoll(bothPlaying, false);

  /* Tab 1 clicks per-track BTA on '23271' — RPC is STILL IN FLIGHT */
  now = 5100;
  const btaP = tab1.HX.backToArrangement('23271');
  const clearBeforeResolve = tab1.broadcasts.filter((m) => m && m.op === 'clear-track');

  /* While Tab 1's RPC is still in flight (now=5120), Tab 2 starts a poll that hits Engine mid-stop
     and will return stale bothPlaying (23271 still playingSlot: 0)! */
  now = 5120;
  const tab2StalePollP = tab2.startPoll(bothPlaying, true);

  /* Engine finishes cue_stop / cue_back_to_arrangement at now=5200 */
  now = 5200;
  tab1.resolveRpc();
  await btaP;
  const clearAfterResolve = tab1.broadcasts.filter((m) => m && m.op === 'clear-track');
  const syncMsg = clearAfterResolve[clearAfterResolve.length - 1] || null;

  /* Tab 2 receives Tab 1's post-RPC 'clear-track' broadcast at now=5210 */
  now = 5210;
  if (syncMsg) tab2.HX.emit('bta-sync', syncMsg);

  /* Now Tab 2's pre-broadcast poll resolves with stale 23271 playingSlot: 0! */
  now = 5230;
  tab2.resolvePoll();
  await tab2StalePollP;
  const tab2AfterStalePoll = {
    overridden23271: tab2.HX.cues.isTrackOverridden('23271'),
    overridden130: tab2.HX.cues.isTrackOverridden('130'),
    globalOn: tab2.btnBta.classList.contains('on'),
  };

  /* Also verify a fresh poll started AFTER the broadcast with 23271 stopped stays clean,
     and a subsequent real re-launch on 23271 DOES override 23271 again */
  now = 5350;
  await tab2.startPoll(only130Playing, false);
  const tab2AfterCleanPoll = {
    overridden23271: tab2.HX.cues.isTrackOverridden('23271'),
    overridden130: tab2.HX.cues.isTrackOverridden('130'),
  };
  now = 6000;
  await tab2.startPoll(bothPlaying, false);
  const tab2AfterRelaunch = {
    overridden23271: tab2.HX.cues.isTrackOverridden('23271'),
    overridden130: tab2.HX.cues.isTrackOverridden('130'),
  };

  return {
    clearBeforeResolveCount: clearBeforeResolve.length,
    clearAfterResolveCount: clearAfterResolve.length,
    syncMsg,
    tab2AfterStalePoll,
    tab2AfterCleanPoll,
    tab2AfterRelaunch,
  };
}

(async () => {
  const engine050 = await runScenario(['cue_list', 'cue_launch', 'cue_stop']);
  const enginePerTrack = await runScenario(['cue_list', 'cue_launch', 'cue_stop', 'cue_back_to_arrangement']);
  console.log(JSON.stringify({ engine050, enginePerTrack }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        for label in ("engine050", "enginePerTrack"):
            sc = r[label]
            # Broadcast must NOT fire before cue_stop / cue_back_to_arrangement resolves
            self.assertEqual(sc["clearBeforeResolveCount"], 0, f"{label}: broadcasted before RPC resolved")
            # Broadcast MUST fire after RPC resolves, carrying seq and timestamp
            self.assertEqual(sc["clearAfterResolveCount"], 1, f"{label}: missing post-RPC clear-track broadcast")
            msg = sc["syncMsg"]
            self.assertEqual(msg["trackId"], "23271")
            self.assertIsInstance(msg.get("seq"), int)
            self.assertGreater(msg["seq"], 0)
            self.assertIsInstance(msg.get("at"), (int, float))
            self.assertGreaterEqual(msg["at"], 5200)
            # Tab 2's pre-broadcast poll must NOT re-add '23271'
            self.assertFalse(sc["tab2AfterStalePoll"]["overridden23271"], f"{label}: stale poll re-added 23271")
            self.assertTrue(sc["tab2AfterStalePoll"]["overridden130"], f"{label}: 130 should stay overridden")
            self.assertTrue(sc["tab2AfterStalePoll"]["globalOn"], f"{label}: global BTA should stay lit")
            # Clean poll keeps 23271 cleared; later genuine relaunch restores override
            self.assertFalse(sc["tab2AfterCleanPoll"]["overridden23271"])
            self.assertTrue(sc["tab2AfterCleanPoll"]["overridden130"])
            self.assertTrue(sc["tab2AfterRelaunch"]["overridden23271"])

    def test_r8_1_waiting_to_switch_hold_and_handover_durations_engine_state_driven(self):
        """R8-1: Key Arrangement Record handover logic strictly on engine state (no 500ms timer):
        - 1.4s waiting_to_switch hold across a bar (even at None quantize) never reopens/backdates slot 0
        - incoming take opens at the sample engine first reports it playing; outgoing closes at that same sample
        - slot 1 playing 0.2s, 0.6s, 1.5s, and 4.0s before Stop each yields exactly 2 contiguous regions (0 overlap)
        - an open take on a slot the engine reports stopped closes at lastSeenPlayingSample and never reopens."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeEnv() {
  let nowMs = 1000;
  let captures = [];
  let nextRegionId = 1;
  const bus = {};
  const HX = {
    S: {
      session: {
        name: 'R81Test', path: '/tmp/r81', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 128,
        tracks: [{ id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] }],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: false, rec: false, sessionRec: false, beat: 0, anchorBeat: 0, anchorT: 1000 },
    engineSessionPath: '/tmp/r81',
    enginePid: 81001,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample', 'cue_capture_to_arrangement', 'region_resize_samples', 'session_undo', 'session_redo'].includes(n),
      call: async (name, args) => {
        if (name === 'cue_launch' || name === 'cue_stop') return { ok: true };
        if (name === 'transport_play') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_stop') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_locate_sample') return { ok: true, sample: args.sample || 0 };
        if (name === 'cue_capture_to_arrangement') {
          const id = 'r' + (nextRegionId++);
          /* 8.0 s clip (384000 samples) so even a 4.0 s play produces 1 region per take */
          captures.push({ id, track_id: args.track_id, slot: args.slot, at_sample: args.at_sample, end_sample: args.at_sample + 384000 });
          return { ok: true, regionId: id, lengthSamples: 384000 };
        }
        if (name === 'region_resize_samples') {
          const rid = args.region_id || args.regionId;
          const c = captures.find((x) => x.id === rid);
          if (c) {
            const s = args.start_sample != null ? args.start_sample : args.startSample;
            const e = args.end_sample != null ? args.end_sample : args.endSample;
            if (s != null) c.at_sample = s;
            if (e != null) c.end_sample = e;
          }
          return { ok: true };
        }
        return { ok: true };
      },
    },
    tabLeader: { id: 'tab-r81', isLeader: () => true, claim: () => true, broadcast: () => {} },
    $: () => null,
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    pos: () => HX.T.beat,
    serial: (fn) => fn(),
    toast: () => {}, log: () => {},
    play: async () => { HX.T.playing = true; HX.T.anchorBeat = HX.T.beat; HX.T.anchorT = nowMs; return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) }; },
    stop: async () => {
      const endBeat = HX.T.beat;
      HX.T.playing = false;
      HX.cues.captureStopForArrRec(endBeat);
      await HX.cues.flushArrangementRec();
      return { ok: true, sample: Math.round((endBeat / 2) * 48000) };
    },
  };
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, performance: { now: () => nowMs },
    setTimeout: () => 1, clearTimeout: () => {},
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return {
    HX,
    getCaptures: () => captures.slice().sort((a, b) => a.at_sample - b.at_sample || a.slot - b.slot),
    clearCaptures: () => { captures = []; },
  };
}

function snap(sample, rolling, playingSlot, s0State, s1State, opts = {}) {
  const s0Frac = opts.s0Frac != null ? opts.s0Frac : 0;
  const s1Frac = opts.s1Frac != null ? opts.s1Frac : 0;
  return {
    sample, sampleRate: 48000, rolling, scenes: 8,
    tracks: [{
      trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot,
      slots: [
        { slot: 0, name: 'Loop A', state: s0State, queued: !!opts.s0Queued, quantize: 'none', lengthSeconds: 8.0, beats: 16, positionFraction: s0Frac, followAction: 'again' },
        { slot: 1, name: 'Loop B', state: s1State, queued: !!opts.s1Queued, quantize: 'none', lengthSeconds: 8.0, beats: 16, positionFraction: s1Frac, followAction: 'again' },
      ],
    }],
  };
}

async function runHandoverCase(holdSec, slot1DurSec) {
  const env = makeEnv();
  const { HX } = env;
  const SR = 48000;
  const launch1Sample = Math.round(0.6 * SR);                    // 28800
  const switchSample = Math.round((0.6 + holdSec) * SR);         // e.g. 96000 for 1.4s hold
  const stopSample = Math.round((0.6 + holdSec + slot1DurSec) * SR);

  HX.T.playing = false;
  HX.T.rec = true;
  HX.T.beat = 0;
  HX.cues.apply(snap(0, false, -1, 'stopped', 'stopped'), HX.cues._seq(), HX.cues._launchGen().doneGen);

  /* Launch slot 0 (None quantize) */
  await HX.launch('23271', 0);
  for (const t of [0.15, 0.30, 0.45]) {
    const sm = Math.round(t * SR);
    HX.T.beat = (sm / SR) * 2;
    HX.cues.apply(snap(sm, true, 0, 'running', 'stopped', { s0Frac: sm / 384000 }), HX.cues._seq(), HX.cues._launchGen().doneGen);
  }

  /* Launch slot 1 (None quantize) at 0.6s */
  HX.T.beat = (launch1Sample / SR) * 2;
  await HX.launch('23271', 1);

  /* Simulate Engine 0.5.0 holding outgoing slot 0 in waiting_to_switch across the holdSec window (e.g. 1.4s across bar) */
  for (let sm = launch1Sample + 7200; sm < switchSample; sm += 7200) {
    HX.T.beat = (sm / SR) * 2;
    HX.cues.apply(
      snap(sm, true, 0, 'waiting_to_switch', 'waiting_to_start', { s0Frac: sm / 384000, s1Queued: true }),
      HX.cues._seq(), HX.cues._launchGen().doneGen
    );
  }

  /* Engine switches to slot 1 at switchSample; poll every 150ms (7200 samples) until Stop */
  const firstPollAfterSwitch = Math.min(stopSample - 2400, switchSample + 4800);
  for (let sm = firstPollAfterSwitch; sm < stopSample; sm += 7200) {
    HX.T.beat = (sm / SR) * 2;
    HX.cues.apply(
      snap(sm, true, 1, 'stopped', 'running', { s1Frac: Math.max(0, (sm - switchSample) / 384000) }),
      HX.cues._seq(), HX.cues._launchGen().doneGen
    );
  }

  HX.T.beat = (stopSample / SR) * 2;
  await HX.stop();

  const caps = env.getCaptures();
  return { holdSec, slot1DurSec, switchSample, stopSample, caps };
}

async function runStoppedTakeCase() {
  /* Open take on slot 0 -> confirmed playing at 14400 & 28800 -> engine reports stopped at 38400 & 48000 -> Stop at 57600 */
  const env = makeEnv();
  const { HX } = env;
  const SR = 48000;
  HX.T.playing = false;
  HX.T.rec = true;
  HX.T.beat = 0;
  HX.cues.apply(snap(0, false, -1, 'stopped', 'stopped'), HX.cues._seq(), HX.cues._launchGen().doneGen);
  await HX.launch('23271', 0);
  HX.T.beat = (14400 / SR) * 2;
  HX.cues.apply(snap(14400, true, 0, 'running', 'stopped', { s0Frac: 14400 / 384000 }), HX.cues._seq(), HX.cues._launchGen().doneGen);
  HX.T.beat = (28800 / SR) * 2;
  HX.cues.apply(snap(28800, true, 0, 'running', 'stopped', { s0Frac: 28800 / 384000 }), HX.cues._seq(), HX.cues._launchGen().doneGen);
  /* Engine now reports slot 0 stopped at 38400 and stays stopped at 48000 */
  HX.T.beat = (38400 / SR) * 2;
  HX.cues.apply(snap(38400, true, -1, 'stopped', 'stopped'), HX.cues._seq(), HX.cues._launchGen().doneGen);
  const activeAfterStopped = Object.keys(HX.cues.arrRec.active);
  HX.T.beat = (48000 / SR) * 2;
  HX.cues.apply(snap(48000, true, -1, 'stopped', 'stopped'), HX.cues._seq(), HX.cues._launchGen().doneGen);
  HX.T.beat = (57600 / SR) * 2;
  await HX.stop();
  return { activeAfterStopped, caps: env.getCaptures() };
}

(async () => {
  const cases = [];
  /* 1.4s waiting_to_switch hold across a bar + slot 1 playing 0.2s, 0.6s, 1.5s, 4.0s */
  for (const dur of [0.2, 0.6, 1.5, 4.0]) {
    cases.push(await runHandoverCase(1.4, dur));
  }
  /* Immediate handover (0s hold) + slot 1 playing 0.2s, 0.6s, 1.5s, 4.0s */
  for (const dur of [0.2, 0.6, 1.5, 4.0]) {
    cases.push(await runHandoverCase(0, dur));
  }
  const stoppedCase = await runStoppedTakeCase();
  console.log(JSON.stringify({ cases, stoppedCase }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        for c in r["cases"]:
            label = f"hold={c['holdSec']}s dur={c['slot1DurSec']}s"
            caps = c["caps"]
            self.assertEqual(len(caps), 2, f"{label}: expected 2 regions, got {caps}")
            self.assertEqual(caps[0]["slot"], 0, f"{label}: {caps}")
            self.assertEqual(caps[1]["slot"], 1, f"{label}: {caps}")
            self.assertEqual(caps[0]["at_sample"], 0, f"{label}: {caps}")
            self.assertEqual(caps[0]["end_sample"], c["switchSample"], f"{label}: outgoing must close at switch sample {caps}")
            self.assertEqual(caps[1]["at_sample"], c["switchSample"], f"{label}: incoming must open at switch sample {caps}")
            self.assertEqual(caps[1]["end_sample"], c["stopSample"], f"{label}: {caps}")
            self.assertEqual(caps[1]["at_sample"] - caps[0]["end_sample"], 0, f"{label}: gap/overlap {caps}")

        # Stopped take closed at last sample seen playing (28800) and never reopened
        sc = r["stoppedCase"]
        self.assertEqual(sc["activeAfterStopped"], [])
        self.assertEqual(len(sc["caps"]), 1, sc["caps"])
        self.assertEqual(sc["caps"][0]["slot"], 0)
        self.assertEqual(sc["caps"][0]["at_sample"], 0)
        self.assertEqual(sc["caps"][0]["end_sample"], 28800)

    def test_r8_1_stuck_handover_clears_on_rpc_reject_and_two_missed_polls(self):
        """R8-1 follow-up #1: A None-quantize handover whose launch RPC rejects drops rec.queued
        immediately, and one whose RPC resolves without the engine ever starting/queuing the
        incoming slot drops rec.queued after 2 consecutive missed post-RPC polls — so the outgoing
        one-shot closes cleanly at lastSeenPlayingSample with no take left open."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeEnv(opts = {}) {
  let nowMs = 1000;
  let captures = [];
  let nextRegionId = 1;
  const bus = {};
  const HX = {
    S: {
      session: {
        name: 'R81Gap1', path: '/tmp/r81g1', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 64,
        tracks: [{ id: '23271', name: 'OneShots', kind: 'audio', real: true, clips: [] }],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: false, rec: false, sessionRec: false, beat: 0, anchorBeat: 0, anchorT: 1000 },
    engineSessionPath: '/tmp/r81g1',
    enginePid: 81101,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample', 'cue_capture_to_arrangement', 'region_resize_samples', 'session_undo', 'session_redo'].includes(n),
      call: async (name, args) => {
        if (name === 'cue_launch') {
          if (opts.rejectSlot1 && args && args.slot === 1) {
            throw new Error('slot 1 empty or invalid');
          }
          return { ok: true };
        }
        if (name === 'cue_stop') return { ok: true };
        if (name === 'transport_play') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_stop') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_locate_sample') return { ok: true, sample: args.sample || 0 };
        if (name === 'cue_capture_to_arrangement') {
          const id = 'r' + (nextRegionId++);
          captures.push({ id, track_id: args.track_id, slot: args.slot, at_sample: args.at_sample, end_sample: args.at_sample + 192000 });
          return { ok: true, regionId: id, lengthSamples: 192000 };
        }
        if (name === 'region_resize_samples') {
          const rid = args.region_id || args.regionId;
          const c = captures.find((x) => x.id === rid);
          if (c) {
            const s = args.start_sample != null ? args.start_sample : args.startSample;
            const e = args.end_sample != null ? args.end_sample : args.endSample;
            if (s != null) c.at_sample = s;
            if (e != null) c.end_sample = e;
          }
          return { ok: true };
        }
        return { ok: true };
      },
    },
    tabLeader: { id: 'tab-g1', isLeader: () => true, claim: () => true, broadcast: () => {} },
    $: () => null,
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    pos: () => HX.T.beat,
    serial: (fn) => fn(),
    toast: () => {}, log: () => {},
    play: async () => { HX.T.playing = true; HX.T.anchorBeat = HX.T.beat; HX.T.anchorT = nowMs; return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) }; },
    stop: async () => {
      const endBeat = HX.T.beat;
      HX.T.playing = false;
      HX.cues.captureStopForArrRec(endBeat);
      await HX.cues.flushArrangementRec();
      return { ok: true, sample: Math.round((endBeat / 2) * 48000) };
    },
  };
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, performance: { now: () => nowMs },
    setTimeout: () => 1, clearTimeout: () => {},
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return { HX, getCaptures: () => captures.slice().sort((a, b) => a.at_sample - b.at_sample || a.slot - b.slot) };
}

function snap(sample, rolling, playingSlot) {
  return {
    sample, sampleRate: 48000, rolling, scenes: 8,
    tracks: [{
      trackId: '23271', name: 'OneShots', dataType: 'audio', playingSlot,
      slots: [
        { slot: 0, name: 'Hit A', state: playingSlot === 0 ? 'running' : 'stopped', queued: false, quantize: 'none', lengthSeconds: 2.0, beats: 4, positionFraction: playingSlot === 0 ? sample / 96000 : 0, followAction: 'none' },
        { slot: 1, name: 'Bad B', state: 'stopped', queued: false, quantize: 'none', lengthSeconds: 2.0, beats: 4, positionFraction: 0, followAction: 'none' },
      ],
    }],
  };
}

(async () => {
  /* A: Launch RPC rejects -> rec.queued dropped immediately -> outgoing one-shot ends cleanly */
  const envA = makeEnv({ rejectSlot1: true });
  const HA = envA.HX;
  HA.T.playing = false; HA.T.rec = true; HA.T.beat = 0;
  HA.cues.apply(snap(0, false, -1), HA.cues._seq(), HA.cues._launchGen().doneGen);
  await HA.launch('23271', 0);
  HA.T.beat = (14400 / 48000) * 2;
  HA.cues.apply(snap(14400, true, 0), HA.cues._seq(), HA.cues._launchGen().doneGen);
  HA.T.beat = (24000 / 48000) * 2;
  await HA.launch('23271', 1);
  const queuedAfterReject = Object.keys(HA.cues.arrRec.queued);
  /* Outgoing one-shot plays until 38400, then ends on its own at 48000 */
  HA.T.beat = (38400 / 48000) * 2;
  HA.cues.apply(snap(38400, true, 0), HA.cues._seq(), HA.cues._launchGen().doneGen);
  HA.T.beat = (48000 / 48000) * 2;
  HA.cues.apply(snap(48000, true, -1), HA.cues._seq(), HA.cues._launchGen().doneGen);
  const activeAfterOneShotEndA = Object.keys(HA.cues.arrRec.active);
  const completedBeforeStopA = HA.cues.arrRec.completed.length;
  await HA.cues.flushArrangementRec();

  /* B: Launch RPC resolves without starting -> 2 consecutive missed polls drop rec.queued -> one-shot ends 1s later */
  const envB = makeEnv({ rejectSlot1: false });
  const HB = envB.HX;
  HB.T.playing = false; HB.T.rec = true; HB.T.beat = 0;
  HB.cues.apply(snap(0, false, -1), HB.cues._seq(), HB.cues._launchGen().doneGen);
  await HB.launch('23271', 0);
  HB.T.beat = (14400 / 48000) * 2;
  HB.cues.apply(snap(14400, true, 0), HB.cues._seq(), HB.cues._launchGen().doneGen);
  HB.T.beat = (24000 / 48000) * 2;
  await HB.launch('23271', 1);
  const queuedRightAfterResolve = Object.keys(HB.cues.arrRec.queued);
  /* Poll 1 after resolve: slot 1 neither playing nor queued */
  HB.T.beat = (31200 / 48000) * 2;
  HB.cues.apply(snap(31200, true, 0), HB.cues._seq(), HB.cues._launchGen().doneGen);
  const queuedAfter1Missed = Object.keys(HB.cues.arrRec.queued);
  /* Poll 2 after resolve: slot 1 still neither playing nor queued -> drop rec.queued */
  HB.T.beat = (38400 / 48000) * 2;
  HB.cues.apply(snap(38400, true, 0), HB.cues._seq(), HB.cues._launchGen().doneGen);
  const queuedAfter2Missed = Object.keys(HB.cues.arrRec.queued);
  /* Outgoing one-shot plays until 1s after handover (72000) and ends on its own at 79200 */
  HB.T.beat = (72000 / 48000) * 2;
  HB.cues.apply(snap(72000, true, 0), HB.cues._seq(), HB.cues._launchGen().doneGen);
  HB.T.beat = (79200 / 48000) * 2;
  HB.cues.apply(snap(79200, true, -1), HB.cues._seq(), HB.cues._launchGen().doneGen);
  const activeAfterOneShotEndB = Object.keys(HB.cues.arrRec.active);
  const completedBeforeStopB = HB.cues.arrRec.completed.length;
  await HB.cues.flushArrangementRec();

  console.log(JSON.stringify({
    caseA: { queuedAfterReject, activeAfterOneShotEnd: activeAfterOneShotEndA, completedBeforeStop: completedBeforeStopA, caps: envA.getCaptures() },
    caseB: { queuedRightAfterResolve, queuedAfter1Missed, queuedAfter2Missed, activeAfterOneShotEnd: activeAfterOneShotEndB, completedBeforeStop: completedBeforeStopB, caps: envB.getCaptures() },
  }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        a = r["caseA"]
        self.assertEqual(a["queuedAfterReject"], [], "rejected launch must drop rec.queued immediately")
        self.assertEqual(a["activeAfterOneShotEnd"], [], "no take left open after one-shot ends")
        self.assertEqual(a["completedBeforeStop"], 1)
        self.assertEqual(len(a["caps"]), 1, a["caps"])
        self.assertEqual(a["caps"][0]["slot"], 0)
        self.assertEqual(a["caps"][0]["at_sample"], 0)
        self.assertEqual(a["caps"][0]["end_sample"], 38400)

        b = r["caseB"]
        self.assertEqual(b["queuedRightAfterResolve"], ["23271"])
        self.assertEqual(b["queuedAfter1Missed"], ["23271"])
        self.assertEqual(b["queuedAfter2Missed"], [], "2 consecutive missed post-RPC polls must drop rec.queued")
        self.assertEqual(b["activeAfterOneShotEnd"], [], "no take left open after one-shot ends 1s later")
        self.assertEqual(b["completedBeforeStop"], 1)
        self.assertEqual(len(b["caps"]), 1, b["caps"])
        self.assertEqual(b["caps"][0]["slot"], 0)
        self.assertEqual(b["caps"][0]["at_sample"], 0)
        self.assertEqual(b["caps"][0]["end_sample"], 72000)

    def test_r8_1_follow_action_stop_at_1_bar_with_150ms_polls_ends_exactly_on_bar(self):
        """R8-1 follow-up #2: When a quantized slot stops naturally or via follow-action Stop with no
        stoppingAt target and the quantize boundary snapped up from lastSeenPlayingSample lies in
        (lastSeenPlayingSample, nowSample], the region ends exactly on that bar boundary."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeEnv() {
  let nowMs = 1000;
  let captures = [];
  let nextRegionId = 1;
  const bus = {};
  const HX = {
    S: {
      session: {
        name: 'R81Gap2', path: '/tmp/r81g2', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 64,
        tracks: [{ id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] }],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: false, rec: false, sessionRec: false, beat: 0, anchorBeat: 0, anchorT: 1000 },
    engineSessionPath: '/tmp/r81g2',
    enginePid: 81201,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample', 'cue_capture_to_arrangement', 'region_resize_samples', 'session_undo', 'session_redo'].includes(n),
      call: async (name, args) => {
        if (name === 'cue_launch' || name === 'cue_stop') return { ok: true };
        if (name === 'transport_play') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_stop') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_locate_sample') return { ok: true, sample: args.sample || 0 };
        if (name === 'cue_capture_to_arrangement') {
          const id = 'r' + (nextRegionId++);
          captures.push({ id, track_id: args.track_id, slot: args.slot, at_sample: args.at_sample, end_sample: args.at_sample + 192000 });
          return { ok: true, regionId: id, lengthSamples: 192000 };
        }
        if (name === 'region_resize_samples') {
          const rid = args.region_id || args.regionId;
          const c = captures.find((x) => x.id === rid);
          if (c) {
            const s = args.start_sample != null ? args.start_sample : args.startSample;
            const e = args.end_sample != null ? args.end_sample : args.endSample;
            if (s != null) c.at_sample = s;
            if (e != null) c.end_sample = e;
          }
          return { ok: true };
        }
        return { ok: true };
      },
    },
    tabLeader: { id: 'tab-g2', isLeader: () => true, claim: () => true, broadcast: () => {} },
    $: () => null,
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    pos: () => HX.T.beat,
    serial: (fn) => fn(),
    toast: () => {}, log: () => {},
    play: async () => { HX.T.playing = true; HX.T.anchorBeat = HX.T.beat; HX.T.anchorT = nowMs; return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) }; },
    stop: async () => {
      const endBeat = HX.T.beat;
      HX.T.playing = false;
      HX.cues.captureStopForArrRec(endBeat);
      await HX.cues.flushArrangementRec();
      return { ok: true, sample: Math.round((endBeat / 2) * 48000) };
    },
  };
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, performance: { now: () => nowMs },
    setTimeout: () => 1, clearTimeout: () => {},
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return { HX, getCaptures: () => captures.slice().sort((a, b) => a.at_sample - b.at_sample || a.slot - b.slot) };
}

function snapBar(sample, rolling, playingSlot) {
  return {
    sample, sampleRate: 48000, rolling, scenes: 8,
    tracks: [{
      trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot,
      slots: [
        { slot: 0, name: 'BarLoop', state: playingSlot === 0 ? 'running' : 'stopped', queued: false, quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: playingSlot === 0 ? sample / 192000 : 0, followAction: 'stop' },
      ],
    }],
  };
}

(async () => {
  /* 1. Follow-action Stop at 1 Bar (96000 samples @ 120 BPM 4/4) with 150ms (7200-sample) polls */
  const env1 = makeEnv();
  const H1 = env1.HX;
  H1.T.playing = false; H1.T.rec = true; H1.T.beat = 0;
  H1.cues.apply(snapBar(0, false, -1), H1.cues._seq(), H1.cues._launchGen().doneGen);
  await H1.launch('23271', 0);
  /* 150ms polls up to 1.95s (93600 samples — 2400 samples before bar 2 at 96000) */
  for (let sm = 7200; sm <= 93600; sm += 7200) {
    H1.T.beat = (sm / 48000) * 2;
    H1.cues.apply(snapBar(sm, true, 0), H1.cues._seq(), H1.cues._launchGen().doneGen);
  }
  /* Next 150ms poll at 2.10s (100800): follow-action Stop fired at bar 2 (96000) */
  H1.T.beat = (100800 / 48000) * 2;
  H1.cues.apply(snapBar(100800, true, -1), H1.cues._seq(), H1.cues._launchGen().doneGen);
  const activeAfterBarStop = Object.keys(H1.cues.arrRec.active);
  H1.T.beat = (115200 / 48000) * 2;
  await H1.stop();

  /* 2. Mid-bar natural stop (no bar boundary in (50400, 57600]) -> keeps lastSeenPlayingSample (50400) */
  const env2 = makeEnv();
  const H2 = env2.HX;
  H2.T.playing = false; H2.T.rec = true; H2.T.beat = 0;
  H2.cues.apply(snapBar(0, false, -1), H2.cues._seq(), H2.cues._launchGen().doneGen);
  await H2.launch('23271', 0);
  for (let sm = 7200; sm <= 50400; sm += 7200) {
    H2.T.beat = (sm / 48000) * 2;
    H2.cues.apply(snapBar(sm, true, 0), H2.cues._seq(), H2.cues._launchGen().doneGen);
  }
  H2.T.beat = (57600 / 48000) * 2;
  H2.cues.apply(snapBar(57600, true, -1), H2.cues._seq(), H2.cues._launchGen().doneGen);
  H2.T.beat = (72000 / 48000) * 2;
  await H2.stop();

  console.log(JSON.stringify({
    followActionBarStop: { activeAfterBarStop, caps: env1.getCaptures() },
    midBarStop: { caps: env2.getCaptures() },
  }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        fa = r["followActionBarStop"]
        self.assertEqual(fa["activeAfterBarStop"], [])
        self.assertEqual(len(fa["caps"]), 1, fa["caps"])
        self.assertEqual(fa["caps"][0]["at_sample"], 0)
        self.assertEqual(fa["caps"][0]["end_sample"], 96000, "follow-action Stop at 1 Bar must end exactly on bar 2 (96000)")

        mb = r["midBarStop"]
        self.assertEqual(len(mb["caps"]), 1, mb["caps"])
        self.assertEqual(mb["caps"][0]["at_sample"], 0)
        self.assertEqual(mb["caps"][0]["end_sample"], 50400, "mid-bar stop with no crossed boundary must keep lastSeenPlayingSample")

    def test_r9_4a_none_handover_tail_trim_clamps_to_next_take_zero_overlap(self):
        """R9-4(a): A None-quantize handover within 20 ms (e.g. 272 samples) of the outgoing clip's
        natural end must still tail-trim the outgoing take to the incoming take's exact start sample
        with 0 overlap."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

let nowMs = 1000;
const captures = [];
let nextRegionId = 1;
const bus = {};

const HX = {
  S: {
    session: {
      name: 'R94aTest', path: '/tmp/r94a', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 1024,
      tracks: [{ id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] }],
      returns: [], master: { id: 'm', name: 'Master', isMaster: true },
    },
    ui: { view: 'session', backToArr: false },
    history: [], future: [], launched: {},
  },
  T: { playing: false, rec: false, sessionRec: false, beat: 0, anchorBeat: 0, anchorT: 1000 },
  engineSessionPath: '/tmp/r94a',
  enginePid: 94101,
  mcp: {
    connected: true,
    has: (n) => ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample', 'cue_capture_to_arrangement', 'region_resize_samples', 'session_undo', 'session_redo'].includes(n),
    call: async (name, args) => {
      if (name === 'cue_launch' || name === 'cue_stop') return { ok: true };
      if (name === 'transport_play') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
      if (name === 'transport_stop') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
      if (name === 'transport_locate_sample') return { ok: true, sample: args.sample || 0 };
      if (name === 'cue_capture_to_arrangement') {
        const id = 'r' + (nextRegionId++);
        const len = 103207;
        captures.push({ id, track_id: args.track_id, slot: args.slot, at_sample: args.at_sample, end_sample: args.at_sample + len });
        return { ok: true, regionId: id, lengthSamples: len };
      }
      if (name === 'region_resize_samples') {
        const rid = args.region_id || args.regionId;
        const c = captures.find((x) => x.id === rid);
        if (c) {
          const s = args.start_sample != null ? args.start_sample : args.startSample;
          const e = args.end_sample != null ? args.end_sample : args.endSample;
          if (s != null) c.at_sample = s;
          if (e != null) c.end_sample = e;
        }
        return { ok: true };
      }
      return { ok: true };
    },
  },
  tabLeader: { id: 'tab-r94a', isLeader: () => true, claim: () => true, broadcast: () => {} },
  $: () => null,
  on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
  emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
  track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
  pos: () => HX.T.beat,
  serial: (fn) => fn(),
  toast: () => {}, log: () => {},
  play: async () => { HX.T.playing = true; HX.T.anchorBeat = HX.T.beat; HX.T.anchorT = nowMs; return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) }; },
  stop: async () => {
    const endBeat = HX.T.beat;
    HX.T.playing = false;
    HX.cues.captureStopForArrRec(endBeat);
    await HX.cues.flushArrangementRec();
    return { ok: true, sample: Math.round((endBeat / 2) * 48000) };
  },
};

const ctx = vm.createContext({
  window: null, document: { getElementById: () => null, querySelector: () => null },
  HX, performance: { now: () => nowMs },
  setTimeout: () => 1, clearTimeout: () => {},
  localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
  console,
});
ctx.window = ctx;
vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);

const LEN = 103207;
const LEN_SEC = LEN / 48000;
function snap(sample, rolling, playingSlot, s0State, s1State, frac0, frac1, s1Queued) {
  return {
    sample, sampleRate: 48000, rolling, scenes: 8,
    tracks: [{
      trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot,
      slots: [
        { slot: 0, name: 'Loop A', state: s0State, queued: false, quantize: 'none', lengthSeconds: LEN_SEC, positionFraction: frac0, followAction: 'again' },
        { slot: 1, name: 'Loop B', state: s1State, queued: !!s1Queued, quantize: 'none', lengthSeconds: LEN_SEC, positionFraction: frac1, followAction: 'again' },
      ],
    }],
  };
}

(async () => {
  const start0 = 19680000;
  const switchSample = 19782935; // 272 samples BEFORE start0 + 103207 (= 19783207), inside 20ms (960-sample) tol!
  const stopSample = 19808000;

  HX.T.playing = false; HX.T.rec = true; HX.T.beat = (start0 / 48000) * 2;
  HX.cues.apply(snap(start0, false, -1, 'stopped', 'stopped', 0, 0, false), HX.cues._seq(), HX.cues._launchGen().doneGen);
  await HX.launch('23271', 0);

  HX.T.beat = ((start0 + 24000) / 48000) * 2;
  HX.cues.apply(snap(start0 + 24000, true, 0, 'running', 'stopped', 24000 / LEN, 0, false), HX.cues._seq(), HX.cues._launchGen().doneGen);

  /* Launch slot 1 mid-clip; engine holds waiting_to_switch until switchSample = 19782935 */
  HX.T.beat = ((start0 + 48000) / 48000) * 2;
  await HX.launch('23271', 1);
  HX.cues.apply(snap(start0 + 72000, true, 0, 'waiting_to_switch', 'waiting_to_start', 72000 / LEN, 0, true), HX.cues._seq(), HX.cues._launchGen().doneGen);

  /* Engine switches at 19782935; poll at 19788000 reports slot 1 running */
  HX.T.beat = (19788000 / 48000) * 2;
  HX.cues.apply(snap(19788000, true, 1, 'stopped', 'running', 0, (19788000 - switchSample) / LEN, false), HX.cues._seq(), HX.cues._launchGen().doneGen);

  HX.T.beat = (stopSample / 48000) * 2;
  await HX.stop();

  const sorted = captures.slice().sort((a, b) => a.at_sample - b.at_sample || a.slot - b.slot);
  console.log(JSON.stringify({ caps: sorted, switchSample, stopSample }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        caps = r["caps"]
        self.assertEqual(len(caps), 2, caps)
        self.assertEqual(caps[0]["slot"], 0)
        self.assertEqual(caps[1]["slot"], 1)
        self.assertEqual(caps[0]["end_sample"], r["switchSample"], f"outgoing overlapped by {caps[0]['end_sample'] - caps[1]['at_sample']} samples: {caps}")
        self.assertEqual(caps[1]["at_sample"], r["switchSample"])
        self.assertEqual(caps[1]["end_sample"], r["stopSample"])
        self.assertEqual(caps[1]["at_sample"] - caps[0]["end_sample"], 0)

    def test_r9_4b_rejected_none_retrigger_leaves_active_take_as_one_region(self):
        """R9-4(b): A rejected None-quantize retrigger on an active slot must NOT split the active
        take into two regions; a successful None-quantize retrigger still splits cleanly."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeEnv(rejectRetrigger) {
  let nowMs = 1000;
  const captures = [];
  let nextRegionId = 1;
  let launchCount = 0;
  let pendingReject = null;
  const bus = {};
  const HX = {
    S: {
      session: {
        name: 'R94bTest', path: '/tmp/r94b', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 64,
        tracks: [{ id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] }],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: false, rec: false, sessionRec: false, beat: 0, anchorBeat: 0, anchorT: 1000 },
    engineSessionPath: '/tmp/r94b',
    enginePid: 94201,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample', 'cue_capture_to_arrangement', 'region_resize_samples', 'session_undo', 'session_redo'].includes(n),
      call: async (name, args) => {
        if (name === 'cue_launch') {
          launchCount++;
          if (rejectRetrigger && launchCount === 2) {
            await new Promise((_, reject) => { pendingReject = () => reject(new Error('retrigger rejected')); });
          }
          return { ok: true };
        }
        if (name === 'cue_stop') return { ok: true };
        if (name === 'transport_play') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_stop') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_locate_sample') return { ok: true, sample: args.sample || 0 };
        if (name === 'cue_capture_to_arrangement') {
          const id = 'r' + (nextRegionId++);
          captures.push({ id, track_id: args.track_id, slot: args.slot, at_sample: args.at_sample, end_sample: args.at_sample + 192000 });
          return { ok: true, regionId: id, lengthSamples: 192000 };
        }
        if (name === 'region_resize_samples') {
          const rid = args.region_id || args.regionId;
          const c = captures.find((x) => x.id === rid);
          if (c) {
            const s = args.start_sample != null ? args.start_sample : args.startSample;
            const e = args.end_sample != null ? args.end_sample : args.endSample;
            if (s != null) c.at_sample = s;
            if (e != null) c.end_sample = e;
          }
          return { ok: true };
        }
        return { ok: true };
      },
    },
    tabLeader: { id: 'tab-r94b', isLeader: () => true, claim: () => true, broadcast: () => {} },
    $: () => null,
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    pos: () => HX.T.beat,
    serial: (fn) => fn(),
    toast: () => {}, log: () => {},
    play: async () => { HX.T.playing = true; HX.T.anchorBeat = HX.T.beat; HX.T.anchorT = nowMs; return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) }; },
    stop: async () => {
      const endBeat = HX.T.beat;
      HX.T.playing = false;
      HX.cues.captureStopForArrRec(endBeat);
      await HX.cues.flushArrangementRec();
      return { ok: true, sample: Math.round((endBeat / 2) * 48000) };
    },
  };
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, performance: { now: () => nowMs },
    setTimeout: () => 1, clearTimeout: () => {},
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return { HX, getCaps: () => captures.slice().sort((a, b) => a.at_sample - b.at_sample), triggerReject: () => pendingReject && pendingReject() };
}

function snap(sample, rolling, playingSlot, frac = 0) {
  return {
    sample, sampleRate: 48000, rolling, scenes: 8,
    tracks: [{
      trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot,
      slots: [
        { slot: 0, name: 'Loop A', state: playingSlot === 0 ? 'running' : 'stopped', queued: false, quantize: 'none', lengthSeconds: 4.0, beats: 8, positionFraction: frac, followAction: 'again' },
      ],
    }],
  };
}

(async () => {
  /* A: Rejected None retrigger (with an in-flight poll before rejection) -> 1 unbroken region */
  const envA = makeEnv(true);
  const HA = envA.HX;
  HA.T.playing = false; HA.T.rec = true; HA.T.beat = 0;
  HA.cues.apply(snap(0, false, -1), HA.cues._seq(), HA.cues._launchGen().doneGen);
  await HA.launch('23271', 0);
  HA.T.beat = (14400 / 48000) * 2;
  HA.cues.apply(snap(14400, true, 0, 14400 / 192000), HA.cues._seq(), HA.cues._launchGen().doneGen);

  HA.T.beat = (28800 / 48000) * 2;
  const retrigP = HA.launch('23271', 0);
  /* Poll arrives while retrigger RPC is still in flight */
  HA.cues.apply(snap(30000, true, 0, 30000 / 192000), HA.cues._seq(), HA.cues._launchGen().doneGen);
  envA.triggerReject();
  await retrigP;

  HA.T.beat = (48000 / 48000) * 2;
  HA.cues.apply(snap(48000, true, 0, 48000 / 192000), HA.cues._seq(), HA.cues._launchGen().doneGen);
  HA.T.beat = (57600 / 48000) * 2;
  await HA.stop();

  /* B: Accepted None retrigger -> 2 contiguous regions */
  const envB = makeEnv(false);
  const HB = envB.HX;
  HB.T.playing = false; HB.T.rec = true; HB.T.beat = 0;
  HB.cues.apply(snap(0, false, -1), HB.cues._seq(), HB.cues._launchGen().doneGen);
  await HB.launch('23271', 0);
  HB.T.beat = (14400 / 48000) * 2;
  HB.cues.apply(snap(14400, true, 0, 14400 / 192000), HB.cues._seq(), HB.cues._launchGen().doneGen);
  HB.T.beat = (28800 / 48000) * 2;
  await HB.launch('23271', 0);
  HB.T.beat = (36000 / 48000) * 2;
  HB.cues.apply(snap(36000, true, 0, (36000 - 28800) / 192000), HB.cues._seq(), HB.cues._launchGen().doneGen);
  HB.T.beat = (57600 / 48000) * 2;
  await HB.stop();

  console.log(JSON.stringify({ rejectedCaps: envA.getCaps(), acceptedCaps: envB.getCaps() }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        rej = r["rejectedCaps"]
        self.assertEqual(len(rej), 1, f"rejected None retrigger must leave 1 unbroken region: {rej}")
        self.assertEqual(rej[0]["at_sample"], 0)
        self.assertEqual(rej[0]["end_sample"], 57600)

        acc = r["acceptedCaps"]
        self.assertEqual(len(acc), 2, f"accepted None retrigger should split into 2 regions: {acc}")
        self.assertEqual(acc[0]["at_sample"], 0)
        self.assertEqual(acc[0]["end_sample"], 28800)
        self.assertEqual(acc[1]["at_sample"], 28800)
        self.assertEqual(acc[1]["end_sample"], 57600)

    def test_r9_4c_rejected_second_handover_preserves_first_queued_handover(self):
        """R9-4(c): A rejected second handover must not wipe an already-queued first handover,
        and a late-rejecting older launch must never drop a newer queued entry."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeEnv() {
  let nowMs = 1000;
  const captures = [];
  let nextRegionId = 1;
  let slot2Mode = 'reject';
  let deferredSlot2Reject = null;
  const bus = {};
  const HX = {
    S: {
      session: {
        name: 'R94cTest', path: '/tmp/r94c', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 64,
        tracks: [{ id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] }],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: false, rec: false, sessionRec: false, beat: 0, anchorBeat: 0, anchorT: 1000 },
    engineSessionPath: '/tmp/r94c',
    enginePid: 94301,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample', 'cue_capture_to_arrangement', 'region_resize_samples', 'session_undo', 'session_redo'].includes(n),
      call: async (name, args) => {
        if (name === 'cue_launch') {
          if (args && args.slot === 2 && slot2Mode === 'reject') throw new Error('slot 2 rejected');
          if (args && args.slot === 2 && slot2Mode === 'defer-reject') {
            await new Promise((_, reject) => { deferredSlot2Reject = () => reject(new Error('late slot 2 reject')); });
          }
          return { ok: true };
        }
        if (name === 'cue_stop') return { ok: true };
        if (name === 'transport_play') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_stop') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        if (name === 'transport_locate_sample') return { ok: true, sample: args.sample || 0 };
        if (name === 'cue_capture_to_arrangement') {
          const id = 'r' + (nextRegionId++);
          captures.push({ id, track_id: args.track_id, slot: args.slot, at_sample: args.at_sample, end_sample: args.at_sample + 192000 });
          return { ok: true, regionId: id, lengthSamples: 192000 };
        }
        if (name === 'region_resize_samples') {
          const rid = args.region_id || args.regionId;
          const c = captures.find((x) => x.id === rid);
          if (c) {
            const s = args.start_sample != null ? args.start_sample : args.startSample;
            const e = args.end_sample != null ? args.end_sample : args.endSample;
            if (s != null) c.at_sample = s;
            if (e != null) c.end_sample = e;
          }
          return { ok: true };
        }
        return { ok: true };
      },
    },
    tabLeader: { id: 'tab-r94c', isLeader: () => true, claim: () => true, broadcast: () => {} },
    $: () => null,
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    pos: () => HX.T.beat,
    serial: (fn) => fn(),
    toast: () => {}, log: () => {},
    play: async () => { HX.T.playing = true; HX.T.anchorBeat = HX.T.beat; HX.T.anchorT = nowMs; return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) }; },
    stop: async () => {
      const endBeat = HX.T.beat;
      HX.T.playing = false;
      HX.cues.captureStopForArrRec(endBeat);
      await HX.cues.flushArrangementRec();
      return { ok: true, sample: Math.round((endBeat / 2) * 48000) };
    },
  };
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, performance: { now: () => nowMs },
    setTimeout: () => 1, clearTimeout: () => {},
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return {
    HX,
    setSlot2Mode: (m) => { slot2Mode = m; },
    rejectSlot2: () => deferredSlot2Reject && deferredSlot2Reject(),
    getCaps: () => captures.slice().sort((a, b) => a.at_sample - b.at_sample || a.slot - b.slot),
  };
}

function snap(sample, rolling, playingSlot, s0State, s1State, s1Queued, s1Frac = 0) {
  return {
    sample, sampleRate: 48000, rolling, scenes: 8,
    tracks: [{
      trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot,
      slots: [
        { slot: 0, name: 'Loop A', state: s0State, queued: false, quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: playingSlot === 0 ? sample / 192000 : 0, followAction: 'again' },
        { slot: 1, name: 'Loop B', state: s1State, queued: !!s1Queued, quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: s1Frac, followAction: 'again' },
        { slot: 2, name: 'Loop C', state: 'stopped', queued: false, quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0, followAction: 'again' },
        { slot: 3, name: 'Loop D', state: 'stopped', queued: false, quantize: 'bar', lengthSeconds: 4.0, beats: 8, positionFraction: 0, followAction: 'again' },
      ],
    }],
  };
}

(async () => {
  /* A: Slot 1 queued -> slot 2 handover rejects -> slot 1 stays queued & captures cleanly at bar 2 (96000) */
  const envA = makeEnv();
  const HA = envA.HX;
  HA.T.playing = false; HA.T.rec = true; HA.T.beat = 0;
  HA.cues.apply(snap(0, false, -1, 'stopped', 'stopped', false), HA.cues._seq(), HA.cues._launchGen().doneGen);
  await HA.launch('23271', 0);
  HA.T.beat = (24000 / 48000) * 2;
  HA.cues.apply(snap(24000, true, 0, 'running', 'stopped', false), HA.cues._seq(), HA.cues._launchGen().doneGen);

  /* Queue first handover to slot 1 (bar 2 = 96000) */
  HA.T.beat = (36000 / 48000) * 2;
  await HA.launch('23271', 1);
  const q1BeforeReject = HA.cues.arrRec.queued['23271'] ? { slot: HA.cues.arrRec.queued['23271'].slot, seq: HA.cues.arrRec.queued['23271'].queuedAtSeq } : null;

  /* Attempt second handover to slot 2, which rejects */
  HA.T.beat = (48000 / 48000) * 2;
  await HA.launch('23271', 2);
  const q1AfterReject = HA.cues.arrRec.queued['23271'] ? { slot: HA.cues.arrRec.queued['23271'].slot, seq: HA.cues.arrRec.queued['23271'].queuedAtSeq } : null;

  /* Bar 2 arrives: slot 1 starts playing at 96000, stops at 144000 */
  HA.T.beat = (103200 / 48000) * 2;
  HA.cues.apply(snap(103200, true, 1, 'stopped', 'running', false, (103200 - 96000) / 192000), HA.cues._seq(), HA.cues._launchGen().doneGen);
  HA.T.beat = (144000 / 48000) * 2;
  await HA.stop();

  /* B: Older launch (slot 2) rejects AFTER a newer launch (slot 3) is queued -> never drops newer entry */
  const envB = makeEnv();
  const HB = envB.HX;
  envB.setSlot2Mode('defer-reject');
  HB.T.playing = false; HB.T.rec = true; HB.T.beat = 0;
  HB.cues.apply(snap(0, false, -1, 'stopped', 'stopped', false), HB.cues._seq(), HB.cues._launchGen().doneGen);
  await HB.launch('23271', 0);
  HB.T.beat = (24000 / 48000) * 2;
  const p2 = HB.launch('23271', 2);
  HB.T.beat = (36000 / 48000) * 2;
  await HB.launch('23271', 3);
  envB.rejectSlot2();
  await p2;
  const qNewerAfterOlderReject = HB.cues.arrRec.queued['23271'] ? HB.cues.arrRec.queued['23271'].slot : null;

  console.log(JSON.stringify({ q1BeforeReject, q1AfterReject, capsA: envA.getCaps(), qNewerAfterOlderReject }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        self.assertEqual(r["q1BeforeReject"]["slot"], 1)
        self.assertEqual(r["q1AfterReject"], r["q1BeforeReject"], "rejected second handover must preserve first queued handover")
        caps = r["capsA"]
        self.assertEqual(len(caps), 2, caps)
        self.assertEqual(caps[0]["slot"], 0)
        self.assertEqual(caps[0]["at_sample"], 0)
        self.assertEqual(caps[0]["end_sample"], 96000)
        self.assertEqual(caps[1]["slot"], 1)
        self.assertEqual(caps[1]["at_sample"], 96000)
        self.assertEqual(caps[1]["end_sample"], 144000)
        self.assertEqual(r["qNewerAfterOlderReject"], 3, "late rejection of older launch must not drop newer queued entry")

    def test_r9_4d_empty_slot_scene_launch_checks_target_cue_isolated_and_clears_stopping_at_on_reject(self):
        """R9-4(d): Empty-slot scene_launch must check cueIsolated on target slot n (not actSlot),
        and must clear/restore rec.stoppingAt if scene_launch rejects."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeEnv(rejectScene) {
  let nowMs = 1000;
  const bus = {};
  const HX = {
    S: {
      session: {
        name: 'R94dTest', path: '/tmp/r94d', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 64,
        tracks: [
          { id: '312', name: 'Synth', kind: 'audio', real: true, clips: [] },
          { id: '130', name: 'Drums', kind: 'midi', real: true, clips: [] },
        ],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: false, rec: false, sessionRec: false, beat: 0, anchorBeat: 0, anchorT: 1000 },
    engineSessionPath: '/tmp/r94d',
    enginePid: 94401,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'scene_launch', 'cue_stop', 'transport_play', 'transport_stop', 'transport_locate_sample'].includes(n),
      call: async (name, args) => {
        if (name === 'scene_launch' && rejectScene) throw new Error('scene_launch rejected');
        if (name === 'transport_play') return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) };
        return { ok: true };
      },
    },
    tabLeader: { id: 'tab-r94d', isLeader: () => true, claim: () => true, broadcast: () => {} },
    $: () => null,
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    pos: () => HX.T.beat,
    serial: (fn) => fn(),
    toast: () => {}, log: () => {},
    play: async () => { HX.T.playing = true; HX.T.anchorBeat = HX.T.beat; HX.T.anchorT = nowMs; return { ok: true, sample: Math.round((HX.T.beat / 2) * 48000) }; },
  };
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, performance: { now: () => nowMs },
    setTimeout: () => 1, clearTimeout: () => {},
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return HX;
}

const initSnap = {
  sample: 0, sampleRate: 48000, rolling: false, scenes: 8,
  tracks: [
    {
      trackId: '312', name: 'Synth', dataType: 'audio', playingSlot: -1,
      slots: [
        { slot: 0, name: 'Pad', empty: false, state: 'stopped', quantize: 'bar', cueIsolated: false, lengthSeconds: 4.0, beats: 8 },
        /* Target empty slot 5 has Stop Button removed (cueIsolated: true) */
        { slot: 5, name: '', empty: true, state: 'stopped', quantize: 'bar', cueIsolated: true },
      ],
    },
    {
      trackId: '130', name: 'Drums', dataType: 'midi', playingSlot: -1,
      slots: [
        /* Active slot 0 has cueIsolated: true, while empty target slot 5 is NOT isolated (normal Stop button) */
        { slot: 0, name: 'Beat', empty: false, state: 'stopped', quantize: 'bar', cueIsolated: true, lengthSeconds: 4.0, beats: 8 },
        { slot: 5, name: '', empty: true, state: 'stopped', quantize: 'bar', cueIsolated: false },
      ],
    },
  ],
};

const runningBothSnap = {
  sample: 12000, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [
    {
      trackId: '312', name: 'Synth', dataType: 'audio', playingSlot: 0,
      slots: [
        { slot: 0, name: 'Pad', empty: false, state: 'running', quantize: 'bar', cueIsolated: false, lengthSeconds: 4.0, beats: 8, positionFraction: 12000 / 192000 },
        { slot: 5, name: '', empty: true, state: 'stopped', quantize: 'bar', cueIsolated: true },
      ],
    },
    {
      trackId: '130', name: 'Drums', dataType: 'midi', playingSlot: 0,
      slots: [
        { slot: 0, name: 'Beat', empty: false, state: 'running', quantize: 'bar', cueIsolated: true, lengthSeconds: 4.0, beats: 8, positionFraction: 12000 / 192000 },
        { slot: 5, name: '', empty: true, state: 'stopped', quantize: 'bar', cueIsolated: false },
      ],
    },
  ],
};

(async () => {
  /* A: Accepted scene_launch(5):
     - track 312 target slot 5 is empty + cueIsolated:true -> MUST NOT set stoppingAt['312'] or queue slot 5
     - track 130 target slot 5 is empty + cueIsolated:false (even though actSlot 0 has cueIsolated:true) -> MUST set stoppingAt['130'] */
  const HA = makeEnv(false);
  HA.T.playing = false; HA.T.rec = true; HA.T.beat = 0;
  HA.cues.apply(initSnap, HA.cues._seq(), HA.cues._launchGen().doneGen);
  await HA.launchScene(0);
  HA.T.beat = 0.5;
  HA.cues.apply(runningBothSnap, HA.cues._seq(), HA.cues._launchGen().doneGen);
  HA.T.beat = 1.0; // sample 24000, mid-bar 1
  await HA.launchScene(5);
  const resAccepted = {
    stoppingAt: Object.assign({}, HA.cues.arrRec.stoppingAt),
    queued: Object.keys(HA.cues.arrRec.queued),
  };

  /* B: Rejected scene_launch(5): MUST clear rec.stoppingAt['130'] that it set */
  const HB = makeEnv(true);
  HB.T.playing = false; HB.T.rec = true; HB.T.beat = 0;
  HB.cues.apply(initSnap, HB.cues._seq(), HB.cues._launchGen().doneGen);
  await HB.launch('312', 0);
  await HB.launch('130', 0);
  HB.T.beat = 0.5;
  HB.cues.apply(runningBothSnap, HB.cues._seq(), HB.cues._launchGen().doneGen);
  HB.T.beat = 1.0;
  await HB.launchScene(5);
  const resRejected = {
    stoppingAt: Object.assign({}, HB.cues.arrRec.stoppingAt),
    queued: Object.keys(HB.cues.arrRec.queued),
  };

  console.log(JSON.stringify({ resAccepted, resRejected }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        # Accepted scene 5: 312 untouched (target slot 5 cueIsolated: true), 130 scheduled to stop at bar 2 (96000)
        self.assertNotIn("312", r["resAccepted"]["stoppingAt"], r["resAccepted"])
        self.assertEqual(r["resAccepted"]["queued"], [], "empty isolated target slot must not be queued as a clip launch")
        self.assertEqual(r["resAccepted"]["stoppingAt"].get("130"), 96000, r["resAccepted"])
        # Rejected scene 5: stoppingAt cleared cleanly
        self.assertEqual(r["resRejected"]["stoppingAt"], {}, "rejected scene_launch must clear rec.stoppingAt it set")
        self.assertEqual(r["resRejected"]["queued"], [])

    def test_r9_7_per_track_bta_ignores_post_bta_running_poll_until_engine_reports_stopped_or_relaunch(self):
        """R9-7: After per-track Back to Arrangement, ignore engine 'running' for that track (keyed
        on engine state, not a timer) until either the engine reports the slot stopped or a new
        launch on that track is sent after the BTA."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeClassList() {
  const s = new Set();
  return {
    add: (c) => s.add(c),
    remove: (c) => s.delete(c),
    toggle: (c, f) => { if (f === undefined) { if (s.has(c)) s.delete(c); else s.add(c); } else if (f) s.add(c); else s.delete(c); },
    contains: (c) => s.has(c),
  };
}

function makeEnv() {
  let now = 1000;
  let scheduledPoll = null;
  let nextPollSnap = null;
  const bus = {};
  const btnBta = { id: 'btnBackToArr', classList: makeClassList(), setAttribute: () => {}, getAttribute: () => null };
  const HX = {
    S: {
      session: {
        name: 'R97Test', path: '/tmp/r97', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 32,
        tracks: [
          { id: '130', name: 'Drums', kind: 'midi', real: true, clips: [] },
          { id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] },
          { id: '312', name: 'Synth', kind: 'audio', real: true, clips: [] },
        ],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: true, rec: false, sessionRec: false, beat: 4, anchorBeat: 4, anchorT: 1000 },
    engineSessionPath: '/tmp/r97',
    enginePid: 97001,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'cue_stop'].includes(n),
      call: async (name) => {
        if (name === 'cue_list') return nextPollSnap;
        if (name === 'cue_stop') { now += 7; return { ok: true }; }
        return { ok: true };
      },
    },
    tabLeader: { id: 'tab-r97', isLeader: () => true, broadcast: () => {} },
    $: (sel) => (sel === '#btnBackToArr' ? btnBta : null),
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    toast: () => {}, log: () => {},
  };
  const DateProxy = Object.assign(function (...a) { return new Date(...a); }, { now: () => now });
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, Date: DateProxy, performance: { now: () => now },
    setTimeout: (fn) => { scheduledPoll = fn; return 1; },
    clearTimeout: () => {},
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return {
    HX,
    setNow: (v) => { now = v; },
    poll: async (snap) => { nextPollSnap = snap; const fn = scheduledPoll; scheduledPoll = null; await fn(); },
  };
}

function snap(sample, s23271Running) {
  return {
    sample, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: '130', name: 'Drums', dataType: 'midi', playingSlot: 0, slots: [{ slot: 0, name: 'Beat', state: 'running', quantize: 'bar' }] },
      { trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: s23271Running ? 0 : -1,
        slots: [{ slot: 0, name: 'Loop', state: s23271Running ? 'running' : 'stopped', quantize: 'bar' }] },
      { trackId: '312', name: 'Synth', dataType: 'audio', playingSlot: 0, slots: [{ slot: 0, name: 'Pad', state: 'running', quantize: 'bar' }] },
    ],
  };
}

(async () => {
  /* A: Engine keeps reporting 'running' at 51ms (and even 400ms, proving engine-state not timer), then 'stopped' */
  const envA = makeEnv();
  await envA.poll(snap(96000, true));
  envA.setNow(1000);
  await envA.HX.backToArrangement('23271'); // finishes at 1007ms

  /* 51ms after BTA (kicked poll started AFTER trackBtaAt): engine still reports 23271 running */
  envA.setNow(1051);
  await envA.poll(snap(98448, true));
  const at51ms = {
    overridden23271: envA.HX.cues.isTrackOverridden('23271'),
    overridden: Array.from(envA.HX.cues.overridden).sort(),
  };

  /* Still running at 400ms (proving keyed on engine state, not a short timer) */
  envA.setNow(1400);
  await envA.poll(snap(115200, true));
  const at400ms = {
    overridden23271: envA.HX.cues.isTrackOverridden('23271'),
    overridden: Array.from(envA.HX.cues.overridden).sort(),
  };

  /* Engine finally reports 23271 stopped at 1500ms */
  envA.setNow(1500);
  await envA.poll(snap(120000, false));
  const afterStopped = {
    overridden23271: envA.HX.cues.isTrackOverridden('23271'),
    overridden: Array.from(envA.HX.cues.overridden).sort(),
  };

  /* Later genuine playback after stopped was observed DOES override 23271 again */
  envA.setNow(1800);
  await envA.poll(snap(134400, true));
  const afterLaterPlay = {
    overridden23271: envA.HX.cues.isTrackOverridden('23271'),
  };

  /* B: New launch on '23271' right after BTA (before 'stopped' was ever polled) clears the guard */
  const envB = makeEnv();
  await envB.poll(snap(96000, true));
  envB.setNow(1000);
  await envB.HX.backToArrangement('23271');
  envB.setNow(1030);
  await envB.HX.launch('23271', 0);
  envB.setNow(1080);
  await envB.poll(snap(99840, true));
  const afterRelaunchBeforeStop = {
    overridden23271: envB.HX.cues.isTrackOverridden('23271'),
    playingSlot23271: envB.HX.cues.tracks['23271'].playingSlot,
  };

  console.log(JSON.stringify({ at51ms, at400ms, afterStopped, afterLaterPlay, afterRelaunchBeforeStop }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        self.assertFalse(r["at51ms"]["overridden23271"], f"51ms post-BTA running poll must not re-override: {r['at51ms']}")
        self.assertEqual(r["at51ms"]["overridden"], ["130", "312"])
        self.assertFalse(r["at400ms"]["overridden23271"], f"400ms running poll before stopped must not re-override: {r['at400ms']}")
        self.assertEqual(r["at400ms"]["overridden"], ["130", "312"])
        self.assertFalse(r["afterStopped"]["overridden23271"])
        self.assertEqual(r["afterStopped"]["overridden"], ["130", "312"])
        self.assertTrue(r["afterLaterPlay"]["overridden23271"], "new running clip after stopped confirmed should override again")
        self.assertTrue(r["afterRelaunchBeforeStop"]["overridden23271"], "explicit relaunch after BTA must clear guard")
        self.assertEqual(r["afterRelaunchBeforeStop"]["playingSlot23271"], 0)

    def test_r9_7_followup_pending_stop_clears_on_bta_reject_cross_tab_launch_and_safety_timeout(self):
        """R9-7 follow-up: trackBtaPendingStop must never hide a genuinely playing track:
        (a) BTA RPC rejection -> track stays shown as playing
        (b) Cross-tab relaunch (clip or scene) at +100ms -> track shown as playing
        (c) Engine still running at +2s with no local launch -> safety net clears pending and shows playing."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeClassList() {
  const s = new Set();
  return {
    add: (c) => s.add(c),
    remove: (c) => s.delete(c),
    toggle: (c, f) => { if (f === undefined) { if (s.has(c)) s.delete(c); else s.add(c); } else if (f) s.add(c); else s.delete(c); },
    contains: (c) => s.has(c),
  };
}

function makeTab(opts) {
  let scheduledPoll = null;
  let nextPollSnap = null;
  const bus = {};
  const broadcasts = [];
  const btnBta = { id: 'btnBackToArr', classList: makeClassList(), setAttribute: () => {}, getAttribute: () => null };
  const tools = new Set(opts.tools || ['cue_list', 'cue_launch', 'scene_launch', 'cue_stop']);
  const HX = {
    S: {
      session: {
        name: 'R97FTest', path: '/tmp/r97f', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 32,
        tracks: [
          { id: '130', name: 'Drums', kind: 'midi', real: true, clips: [] },
          { id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] },
        ],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: true, rec: false, sessionRec: false, beat: 4, anchorBeat: 4, anchorT: 1000 },
    engineSessionPath: '/tmp/r97f',
    enginePid: 97101,
    mcp: {
      connected: true,
      has: (n) => tools.has(n),
      call: async (name) => {
        if (name === 'cue_list') return nextPollSnap;
        if (opts.rejectBta && (name === 'cue_stop' || name === 'cue_back_to_arrangement')) {
          throw new Error(name + ' failed');
        }
        if (name === 'cue_stop' || name === 'cue_back_to_arrangement') {
          opts.advance(7);
          return { ok: true };
        }
        return { ok: true };
      },
    },
    tabLeader: {
      id: opts.tabId || 'tab-1',
      isLeader: () => opts.isLeader !== false,
      broadcast: (msg) => {
        broadcasts.push(msg);
        if (opts.onBroadcast) opts.onBroadcast(msg);
      },
    },
    $: (sel) => (sel === '#btnBackToArr' ? btnBta : null),
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    toast: () => {}, log: () => {},
  };
  const DateProxy = Object.assign(function (...a) { return new Date(...a); }, { now: () => opts.clock() });
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, Date: DateProxy, performance: { now: () => opts.clock() },
    setTimeout: (fn) => { scheduledPoll = fn; return 1; },
    clearTimeout: () => {},
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return {
    HX, broadcasts,
    poll: async (snap) => { nextPollSnap = snap; const fn = scheduledPoll; scheduledPoll = null; await fn(); },
  };
}

function snap(sample, s23271Running) {
  return {
    sample, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: '130', name: 'Drums', dataType: 'midi', playingSlot: 0, slots: [{ slot: 0, name: 'Beat', state: 'running', quantize: 'bar' }] },
      { trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: s23271Running ? 0 : -1,
        slots: [{ slot: 0, name: 'Loop', state: s23271Running ? 'running' : 'stopped', quantize: 'bar' }] },
    ],
  };
}

(async () => {
  /* (a) BTA rejected (cue_stop fails) -> track stays shown as playing, no clear-track broadcast */
  let nowA = 1000;
  const tabA = makeTab({ rejectBta: true, clock: () => nowA, advance: (d) => { nowA += d; } });
  await tabA.poll(snap(96000, true));
  const btaResA = await tabA.HX.backToArrangement('23271');
  nowA = 1050;
  await tabA.poll(snap(98400, true));
  const resReject = {
    btaRes: btaResA,
    clearBroadcasts: tabA.broadcasts.filter((m) => m && m.op === 'clear-track').length,
    playingSlot: tabA.HX.cues.tracks['23271'].playingSlot,
    slotState: tabA.HX.cues.tracks['23271'].slots[0].state,
    overridden: tabA.HX.cues.isTrackOverridden('23271'),
  };

  /* (a2) BTA with cue_back_to_arrangement + fallback cue_stop both rejected -> stays playing */
  let nowA2 = 1000;
  const tabA2 = makeTab({
    tools: ['cue_list', 'cue_launch', 'cue_stop', 'cue_back_to_arrangement'],
    rejectBta: true, clock: () => nowA2, advance: (d) => { nowA2 += d; },
  });
  await tabA2.poll(snap(96000, true));
  await tabA2.HX.backToArrangement('23271');
  nowA2 = 1050;
  await tabA2.poll(snap(98400, true));
  const resRejectFallback = {
    playingSlot: tabA2.HX.cues.tracks['23271'].playingSlot,
    slotState: tabA2.HX.cues.tracks['23271'].slots[0].state,
    overridden: tabA2.HX.cues.isTrackOverridden('23271'),
  };

  /* (b1) Cross-tab clip relaunch at +100ms -> Tab 1 shows playing */
  let nowB = 1000;
  let tabB1 = null, tabB2 = null;
  tabB1 = makeTab({ tabId: 'b1', isLeader: true, clock: () => nowB, advance: (d) => { nowB += d; }, onBroadcast: (m) => tabB2 && tabB2.HX.emit('bta-sync', m) });
  tabB2 = makeTab({ tabId: 'b2', isLeader: false, clock: () => nowB, advance: (d) => { nowB += d; }, onBroadcast: (m) => tabB1 && tabB1.HX.emit('bta-sync', m) });
  await tabB1.poll(snap(96000, true));
  await tabB2.poll(snap(96000, true));
  await tabB1.HX.backToArrangement('23271'); // completes at 1007
  nowB = 1100; // +100ms: Tab 2 launches 23271
  await tabB2.HX.launch('23271', 0);
  nowB = 1120;
  await tabB1.poll(snap(101760, true));
  const resCrossTabClip = {
    playingSlot: tabB1.HX.cues.tracks['23271'].playingSlot,
    slotState: tabB1.HX.cues.tracks['23271'].slots[0].state,
    overridden: tabB1.HX.cues.isTrackOverridden('23271'),
  };

  /* (b2) Cross-tab scene relaunch at +100ms -> Tab 1 shows playing */
  let nowB2 = 1000;
  let tabS1 = null, tabS2 = null;
  tabS1 = makeTab({ tabId: 's1', isLeader: true, clock: () => nowB2, advance: (d) => { nowB2 += d; }, onBroadcast: (m) => tabS2 && tabS2.HX.emit('bta-sync', m) });
  tabS2 = makeTab({ tabId: 's2', isLeader: false, clock: () => nowB2, advance: (d) => { nowB2 += d; }, onBroadcast: (m) => tabS1 && tabS1.HX.emit('bta-sync', m) });
  await tabS1.poll(snap(96000, true));
  await tabS2.poll(snap(96000, true));
  await tabS1.HX.backToArrangement('23271');
  nowB2 = 1100;
  await tabS2.HX.launchScene(0);
  nowB2 = 1120;
  await tabS1.poll(snap(101760, true));
  const resCrossTabScene = {
    playingSlot: tabS1.HX.cues.tracks['23271'].playingSlot,
    slotState: tabS1.HX.cues.tracks['23271'].slots[0].state,
    overridden: tabS1.HX.cues.isTrackOverridden('23271'),
  };

  /* (c) Engine still running at +2s with no local launch (follow-action / MIDI restart) -> shown as playing */
  let nowC = 1000;
  const tabC = makeTab({ clock: () => nowC, advance: (d) => { nowC += d; } });
  await tabC.poll(snap(96000, true));
  await tabC.HX.backToArrangement('23271'); // completes at 1007
  nowC = 1051;
  await tabC.poll(snap(98448, true));
  const at51ms = {
    playingSlot: tabC.HX.cues.tracks['23271'].playingSlot,
    overridden: tabC.HX.cues.isTrackOverridden('23271'),
  };
  nowC = 3007; // +2.0s after BTA
  await tabC.poll(snap(192336, true));
  const at2000ms = {
    playingSlot: tabC.HX.cues.tracks['23271'].playingSlot,
    slotState: tabC.HX.cues.tracks['23271'].slots[0].state,
    overridden: tabC.HX.cues.isTrackOverridden('23271'),
  };

  console.log(JSON.stringify({ resReject, resRejectFallback, resCrossTabClip, resCrossTabScene, at51ms, at2000ms }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        # (a) BTA rejected
        self.assertIsNone(r["resReject"]["btaRes"])
        self.assertEqual(r["resReject"]["clearBroadcasts"], 0)
        self.assertEqual(r["resReject"]["playingSlot"], 0, r["resReject"])
        self.assertEqual(r["resReject"]["slotState"], "running", r["resReject"])
        self.assertTrue(r["resReject"]["overridden"], r["resReject"])
        self.assertEqual(r["resRejectFallback"]["playingSlot"], 0, r["resRejectFallback"])
        self.assertEqual(r["resRejectFallback"]["slotState"], "running", r["resRejectFallback"])
        self.assertTrue(r["resRejectFallback"]["overridden"], r["resRejectFallback"])
        # (b) Cross-tab relaunch at +100ms
        self.assertEqual(r["resCrossTabClip"]["playingSlot"], 0, r["resCrossTabClip"])
        self.assertEqual(r["resCrossTabClip"]["slotState"], "running", r["resCrossTabClip"])
        self.assertTrue(r["resCrossTabClip"]["overridden"], r["resCrossTabClip"])
        self.assertEqual(r["resCrossTabScene"]["playingSlot"], 0, r["resCrossTabScene"])
        self.assertEqual(r["resCrossTabScene"]["slotState"], "running", r["resCrossTabScene"])
        self.assertTrue(r["resCrossTabScene"]["overridden"], r["resCrossTabScene"])
        # (c) Engine still running at +2s with no local launch
        self.assertEqual(r["at51ms"]["playingSlot"], -1)
        self.assertFalse(r["at51ms"]["overridden"])
        self.assertEqual(r["at2000ms"]["playingSlot"], 0, r["at2000ms"])
        self.assertEqual(r["at2000ms"]["slotState"], "running", r["at2000ms"])
        self.assertTrue(r["at2000ms"]["overridden"], r["at2000ms"])

    def test_r10_2_bta_launch_race_unrelated_bta_sync_and_arrange_view_polling(self):
        """R10-2: (a) BTA<->launch race (single-tab, slot-specific pending, two-tab) must never
        hide a genuinely playing clip; (b) unrelated-track bta-sync 'set' must only touch
        msg.trackIds; (c) pending-suppressed clips must keep polling at 150ms in Arrange View."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeClassList() {
  const s = new Set();
  return {
    add: (c) => s.add(c),
    remove: (c) => s.delete(c),
    toggle: (c, f) => { if (f === undefined) { if (s.has(c)) s.delete(c); else s.add(c); } else if (f) s.add(c); else s.delete(c); },
    contains: (c) => s.has(c),
  };
}

function makeTab(opts) {
  let scheduledPoll = null;
  let scheduledWait = null;
  let nextPollSnap = null;
  let pendingBtaResolve = null;
  const bus = {};
  const broadcasts = [];
  const btnBta = { id: 'btnBackToArr', classList: makeClassList(), setAttribute: () => {}, getAttribute: () => null };
  const HX = {
    S: {
      session: {
        name: 'R102Test', path: '/tmp/r102', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 32,
        tracks: [
          { id: '130', name: 'Drums', kind: 'midi', real: true, clips: [] },
          { id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] },
        ],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: true, rec: false, sessionRec: false, beat: 4, anchorBeat: 4, anchorT: 1000 },
    engineSessionPath: '/tmp/r102',
    enginePid: 10201,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'scene_launch', 'cue_stop'].includes(n),
      call: async (name) => {
        if (name === 'cue_list') return nextPollSnap;
        if (name === 'cue_stop') {
          if (opts.deferBta) {
            return await new Promise((resolve) => { pendingBtaResolve = () => resolve({ ok: true }); });
          }
          if (opts.advance) opts.advance(7);
          return { ok: true };
        }
        if (name === 'cue_launch') return { ok: true };
        return { ok: true };
      },
    },
    tabLeader: {
      id: opts.tabId || 'tab-1',
      isLeader: () => opts.isLeader !== false,
      broadcast: (msg) => {
        broadcasts.push(msg);
        if (opts.onBroadcast) opts.onBroadcast(msg);
      },
    },
    $: (sel) => (sel === '#btnBackToArr' ? btnBta : null),
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    toast: () => {}, log: () => {},
  };
  const DateProxy = Object.assign(function (...a) { return new Date(...a); }, { now: () => opts.clock() });
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, Date: DateProxy, performance: { now: () => opts.clock() },
    setTimeout: (fn, ms) => { scheduledPoll = fn; scheduledWait = ms; return 1; },
    clearTimeout: () => { scheduledPoll = null; scheduledWait = null; },
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return {
    HX, broadcasts, btnBta,
    hasScheduledPoll: () => typeof scheduledPoll === 'function',
    getScheduledWait: () => scheduledWait,
    resolveBta: () => { const fn = pendingBtaResolve; pendingBtaResolve = null; if (fn) fn(); },
    poll: async (snap) => { nextPollSnap = snap; const fn = scheduledPoll; scheduledPoll = null; scheduledWait = null; await fn(); },
  };
}

function makeSnap(sample, play130, play23) {
  return {
    sample, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [
      { trackId: '130', name: 'Drums', dataType: 'midi', playingSlot: play130,
        slots: [{ slot: 0, name: 'Beat', state: play130 === 0 ? 'running' : 'stopped', quantize: 'none' }] },
      { trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: play23,
        slots: [
          { slot: 0, name: 'Loop 0', state: play23 === 0 ? 'running' : 'stopped', quantize: 'none' },
          { slot: 1, name: 'Loop 1', state: play23 === 1 ? 'running' : 'stopped', quantize: 'none' },
        ] },
    ],
  };
}

(async () => {
  /* (a1) Single-tab BTA <-> launch race: launch(23271, 1) while BTA cue_stop is in flight */
  let now1 = 1000;
  const t1 = makeTab({ deferBta: true, clock: () => now1 });
  await t1.poll(makeSnap(96000, -1, 0));
  const btaP = t1.HX.backToArrangement('23271');
  now1 = 1060;
  await t1.HX.launch('23271', 1);
  now1 = 1180;
  t1.resolveBta();
  await btaP;
  now1 = 1220;
  await t1.poll(makeSnap(106560, -1, 1));
  const a1 = {
    playingSlot: t1.HX.cues.tracks['23271'].playingSlot,
    slot1State: t1.HX.cues.tracks['23271'].slots[1].state,
    overridden: t1.HX.cues.isTrackOverridden('23271'),
    clearTrackBroadcasts: t1.broadcasts.filter((m) => m && m.op === 'clear-track').length,
  };

  /* (a2) Slot-specific pending: BTA stopped slot 0 -> slot 0 still suppressed at +50ms,
     but engine reporting DIFFERENT slot 1 at +100ms is shown IMMEDIATELY (not hidden for 1.5s) */
  let now2 = 1000;
  const t2 = makeTab({ clock: () => now2, advance: (d) => { now2 += d; } });
  await t2.poll(makeSnap(96000, -1, 0));
  await t2.HX.backToArrangement('23271'); // completes at 1007 with btaSlot=0
  now2 = 1057;
  await t2.poll(makeSnap(98736, -1, 0));
  const a2SameSlot = {
    playingSlot: t2.HX.cues.tracks['23271'].playingSlot,
    overridden: t2.HX.cues.isTrackOverridden('23271'),
  };
  now2 = 1107; // +100ms: different slot 1 is now playing on engine (e.g. MIDI/follow-action)
  await t2.poll(makeSnap(101136, -1, 1));
  const a2DiffSlot = {
    playingSlot: t2.HX.cues.tracks['23271'].playingSlot,
    slot1State: t2.HX.cues.tracks['23271'].slots[1].state,
    overridden: t2.HX.cues.isTrackOverridden('23271'),
  };

  /* (a3) Two-tab concurrent BTA <-> launch race + stale cross-tab clear-track */
  let now3 = 1000;
  let tabA = null, tabB = null;
  tabA = makeTab({ tabId: 'tabA', deferBta: true, clock: () => now3, onBroadcast: (m) => tabB && tabB.HX.emit('bta-sync', m) });
  tabB = makeTab({ tabId: 'tabB', clock: () => now3, onBroadcast: (m) => tabA && tabA.HX.emit('bta-sync', m) });
  await tabA.poll(makeSnap(96000, -1, 0));
  await tabB.poll(makeSnap(96000, -1, 0));
  const btaA = tabA.HX.backToArrangement('23271'); // started at 1000
  now3 = 1060;
  await tabB.HX.launch('23271', 1); // broadcasts 'set' for 23271 to tabA
  now3 = 1180;
  tabA.resolveBta();
  await btaA;
  now3 = 1220;
  await tabA.poll(makeSnap(106560, -1, 1));
  await tabB.poll(makeSnap(106560, -1, 1));
  /* Also inject an out-of-order earlier clear-track directly into tabB */
  tabB.HX.emit('bta-sync', { type: 'bta-sync', op: 'clear-track', trackId: '23271', slot: 0, startedAt: 1000, at: 1180, ids: [] });
  now3 = 1260;
  await tabB.poll(makeSnap(108480, -1, 1));
  const a3 = {
    tabAPlaying: tabA.HX.cues.tracks['23271'].playingSlot,
    tabAOverridden: tabA.HX.cues.isTrackOverridden('23271'),
    tabBPlaying: tabB.HX.cues.tracks['23271'].playingSlot,
    tabBOverridden: tabB.HX.cues.isTrackOverridden('23271'),
  };

  /* (b) Unrelated-track bta-sync 'set' must NOT wipe 23271 pending-stop or re-add 23271 to overridden */
  let nowB = 1000;
  const tabU = makeTab({ clock: () => nowB, advance: (d) => { nowB += d; } });
  await tabU.poll(makeSnap(96000, 0, 0));
  await tabU.HX.backToArrangement('23271'); // 130 still overridden; 23271 pending-stopped
  nowB = 1050;
  /* Simulate Tab B launching unrelated track 130 before receiving clear-track for 23271 */
  tabU.HX.emit('bta-sync', { type: 'bta-sync', op: 'set', ids: ['130', '23271'], trackIds: ['130'], at: 1050 });
  nowB = 1080;
  /* Engine still reports stale 23271:0 running at +73ms -> pending-stop for 23271 must STILL suppress it */
  await tabU.poll(makeSnap(99840, 0, 0));
  const bRes = {
    overridden130: tabU.HX.cues.isTrackOverridden('130'),
    overridden23271: tabU.HX.cues.isTrackOverridden('23271'),
    playing23271: tabU.HX.cues.tracks['23271'].playingSlot,
  };

  /* (c) Arrange View polling: pending-suppressed clip must keep polling at 150ms in Arrange View
     until either the safety net expires OR engine reports stopped */
  let nowC = 1000;
  const tabArr = makeTab({ clock: () => nowC, advance: (d) => { nowC += d; } });
  await tabArr.poll(makeSnap(96000, -1, 0));
  await tabArr.HX.backToArrangement('23271'); // completes at 1007; only playing track
  tabArr.HX.S.ui.view = 'arrange';
  tabArr.HX.emit('view');
  nowC = 1057;
  /* Poll at +50ms while in Arrange View: engine still reports 23271:0 running (suppressed) */
  await tabArr.poll(makeSnap(98736, -1, 0));
  const cWhilePending = {
    playingSlot: tabArr.HX.cues.tracks['23271'].playingSlot,
    btaLit: tabArr.btnBta.classList.contains('on'),
    hasPoll: tabArr.hasScheduledPoll(),
    waitMs: tabArr.getScheduledWait(),
  };
  /* Advance past 1.5s safety net in Arrange View -> scheduled poll runs and recovers playing clip */
  nowC = 2600;
  await tabArr.poll(makeSnap(172800, -1, 0));
  const cAfterSafetyNet = {
    playingSlot: tabArr.HX.cues.tracks['23271'].playingSlot,
    overridden: tabArr.HX.cues.isTrackOverridden('23271'),
    btaLit: tabArr.btnBta.classList.contains('on'),
    hasPoll: tabArr.hasScheduledPoll(),
    waitMs: tabArr.getScheduledWait(),
  };

  /* (c2) Clean stop in Arrange View: once engine reports stopped, Arrange View stops polling */
  let nowC2 = 1000;
  const tabArr2 = makeTab({ clock: () => nowC2, advance: (d) => { nowC2 += d; } });
  await tabArr2.poll(makeSnap(96000, -1, 0));
  await tabArr2.HX.backToArrangement('23271');
  tabArr2.HX.S.ui.view = 'arrange';
  tabArr2.HX.emit('view');
  nowC2 = 1057;
  await tabArr2.poll(makeSnap(98736, -1, 0));
  const c2StillPolling = tabArr2.hasScheduledPoll();
  nowC2 = 1210;
  await tabArr2.poll(makeSnap(106080, -1, -1));
  const c2StoppedPolling = !tabArr2.hasScheduledPoll();

  console.log(JSON.stringify({ a1, a2SameSlot, a2DiffSlot, a3, bRes, cWhilePending, cAfterSafetyNet, c2StillPolling, c2StoppedPolling }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        # (a1) Single-tab BTA <-> launch race
        self.assertEqual(r["a1"]["playingSlot"], 1, r["a1"])
        self.assertEqual(r["a1"]["slot1State"], "running", r["a1"])
        self.assertTrue(r["a1"]["overridden"], r["a1"])
        self.assertEqual(r["a1"]["clearTrackBroadcasts"], 0, r["a1"])
        # (a2) Slot-specific pending
        self.assertEqual(r["a2SameSlot"]["playingSlot"], -1, r["a2SameSlot"])
        self.assertFalse(r["a2SameSlot"]["overridden"], r["a2SameSlot"])
        self.assertEqual(r["a2DiffSlot"]["playingSlot"], 1, r["a2DiffSlot"])
        self.assertEqual(r["a2DiffSlot"]["slot1State"], "running", r["a2DiffSlot"])
        self.assertTrue(r["a2DiffSlot"]["overridden"], r["a2DiffSlot"])
        # (a3) Two-tab concurrent BTA <-> launch + stale clear-track
        self.assertEqual(r["a3"]["tabAPlaying"], 1, r["a3"])
        self.assertTrue(r["a3"]["tabAOverridden"], r["a3"])
        self.assertEqual(r["a3"]["tabBPlaying"], 1, r["a3"])
        self.assertTrue(r["a3"]["tabBOverridden"], r["a3"])
        # (b) Unrelated-track bta-sync 'set'
        self.assertTrue(r["bRes"]["overridden130"], r["bRes"])
        self.assertFalse(r["bRes"]["overridden23271"], r["bRes"])
        self.assertEqual(r["bRes"]["playing23271"], -1, r["bRes"])
        # (c) Arrange View keeps polling at 150ms while pending-suppressed, then recovers or stops cleanly
        self.assertEqual(r["cWhilePending"]["playingSlot"], -1, r["cWhilePending"])
        self.assertFalse(r["cWhilePending"]["btaLit"], r["cWhilePending"])
        self.assertTrue(r["cWhilePending"]["hasPoll"], r["cWhilePending"])
        self.assertEqual(r["cWhilePending"]["waitMs"], 150, r["cWhilePending"])
        self.assertEqual(r["cAfterSafetyNet"]["playingSlot"], 0, r["cAfterSafetyNet"])
        self.assertTrue(r["cAfterSafetyNet"]["overridden"], r["cAfterSafetyNet"])
        self.assertTrue(r["cAfterSafetyNet"]["btaLit"], r["cAfterSafetyNet"])
        self.assertTrue(r["cAfterSafetyNet"]["hasPoll"], r["cAfterSafetyNet"])
        self.assertEqual(r["cAfterSafetyNet"]["waitMs"], 150, r["cAfterSafetyNet"])
        self.assertTrue(r["c2StillPolling"])
        self.assertTrue(r["c2StoppedPolling"])

    def test_r10_4_empty_slot_scene_launch_isolated_when_engine_omits_empty_slots(self):
        """R10-4: On Engine 0.5.0, cue_list omits empty slots. clips.js must export
        HX.isEmptySlotNoStop, and cues.js launchScene must detect no-stop empty slots via
        app state (HX.isEmptySlotNoStop) and fall back to the real DOM selector
        .slot.no-stop[data-key="tid:slot"], never setting rec.stoppingAt on isolated slots."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function runCuesScenario(mode) {
  let scheduledPoll = null;
  let nextPollSnap = null;
  const queriedSelectors = [];
  const bus = {};
  const noStopSet = new Set(['23271:5']);
  const HX = {
    S: {
      session: {
        name: 'R104Test', path: '/tmp/r104', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 32,
        tracks: [
          { id: '130', name: 'Drums', kind: 'midi', real: true, clips: [] },
          { id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] },
        ],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'arrange', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: true, rec: true, sessionRec: false, beat: 2, anchorBeat: 2, anchorT: 1000 },
    engineSessionPath: '/tmp/r104',
    enginePid: 10401,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'scene_launch', 'cue_stop', 'transport_play'].includes(n),
      call: async (name) => {
        if (name === 'cue_list') return nextPollSnap;
        return { ok: true };
      },
    },
    tabLeader: { id: 'tab-r104', isLeader: () => true, claim: () => true, broadcast: () => {} },
    $: () => null,
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    pos: () => HX.T.beat,
    toast: () => {}, log: () => {},
  };
  if (mode === 'appState') {
    HX.isEmptySlotNoStop = (tid, n) => noStopSet.has(String(tid) + ':' + n);
  }
  const doc = {
    getElementById: () => null,
    querySelector: (sel) => {
      queriedSelectors.push(sel);
      if (mode === 'domFallback' && sel === '.slot.no-stop[data-key="23271:5"]') {
        return { dataset: { key: '23271:5' } };
      }
      return null;
    },
  };
  const ctx = vm.createContext({
    window: null, document: doc, HX,
    performance: { now: () => 1000 },
    setTimeout: (fn) => { scheduledPoll = fn; return 1; },
    clearTimeout: () => {},
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return {
    HX, queriedSelectors,
    poll: async (snap) => { nextPollSnap = snap; const fn = scheduledPoll; scheduledPoll = null; await fn(); },
  };
}

/* Engine 0.5.0 cue_list omits empty slots completely (only slot 0 is present, NO slot 5) */
const snapEngine050 = {
  sample: 48000, sampleRate: 48000, rolling: true, scenes: 8,
  tracks: [
    { trackId: '130', name: 'Drums', dataType: 'midi', playingSlot: 0,
      slots: [{ slot: 0, name: 'Beat', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8 }] },
    { trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot: 0,
      slots: [{ slot: 0, name: 'Loop', state: 'running', quantize: 'bar', lengthSeconds: 4.0, beats: 8 }] },
  ],
};

/* Also verify real clips.js exports HX.isEmptySlotNoStop backed by noStopSlots */
function checkRealClipsExport() {
  const src = fs.readFileSync(path.join(root, 'js/clips.js'), 'utf8');
  const bus = {};
  const byId = {};
  const makeEl = (tagSpec) => {
    const parts = String(tagSpec || 'div').split('.');
    const head = parts[0].split('#');
    const tag = (head[0] || 'div').toUpperCase();
    const cls = new Set(parts.slice(1).filter(Boolean));
    const attrs = {};
    const el = {
      tagName: tag,
      id: head[1] || '',
      style: { setProperty: () => {} },
      dataset: {},
      children: [],
      hidden: false,
      innerHTML: '',
      textContent: '',
      classList: {
        add: (...a) => a.forEach((c) => cls.add(c)),
        remove: (...a) => a.forEach((c) => cls.delete(c)),
        toggle: (c, f) => { if (f === undefined) { if (cls.has(c)) cls.delete(c); else cls.add(c); } else if (f) cls.add(c); else cls.delete(c); },
        contains: (c) => cls.has(c),
      },
      setAttribute: (k, v) => { attrs[k] = String(v); },
      getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
      removeAttribute: (k) => { delete attrs[k]; },
      append: (...kids) => { kids.forEach((k) => { if (k && typeof k === 'object') { k.parentNode = el; el.children.push(k); } }); },
      appendChild: (k) => { if (k && typeof k === 'object') { k.parentNode = el; el.children.push(k); } return k; },
      replaceChildren: (...kids) => { el.children = []; el.append(...kids); },
      addEventListener: () => {},
      removeEventListener: () => {},
      contains: () => false,
      closest: () => null,
      focus: () => {},
      getBoundingClientRect: () => ({ width: 800, height: 600, top: 0, left: 0, right: 800, bottom: 600 }),
      querySelector: () => null,
      querySelectorAll: () => [],
    };
    if (el.id) byId[el.id] = el;
    return el;
  };
  const h = (tagSpec, props, ...kids) => {
    const el = makeEl(tagSpec);
    if (props && typeof props === 'object') {
      for (const [k, v] of Object.entries(props)) {
        if (k === 'id') { el.id = v; byId[v] = el; }
        else if (k === 'class' || k === 'className') String(v).split(/\s+/).filter(Boolean).forEach((c) => el.classList.add(c));
        else el.setAttribute(k, v);
      }
    }
    kids.flat().forEach((k) => { if (k && typeof k === 'object') el.appendChild(k); });
    return el;
  };
  const viewSession = makeEl('div#viewSession');
  const HX = {
    S: {
      session: {
        name: 'ClipsExport', path: '/tmp/r104c', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 32,
        tracks: [{ id: '23271', name: 'Loops', kind: 'audio', real: true, color: '#61afef', clips: [], sends: [], devices: [] }],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true, clips: [], sends: [], devices: [] },
      },
      scenes: Array.from({ length: 8 }, (_, i) => ({ name: 'Scene ' + (i + 1), slots: [] })),
      ui: { view: 'session', selectedScene: 0 },
      history: [], future: [], launched: {},
    },
    T: { playing: false, rec: false, beat: 0 },
    cues: {
      available: () => true,
      tracks: { '23271': { playingSlot: -1, slots: { 0: { slot: 0, name: 'Loop', state: 'stopped' } } } },
      rows: 8, columns: () => HX.S.session.tracks, kick: () => {}, slot: (tid, n) => HX.cues.tracks[tid] && HX.cues.tracks[tid].slots[n],
    },
    mcp: { connected: true, has: () => true, call: async () => ({ ok: true }) },
    h,
    $: (sel) => (sel && sel[0] === '#' ? (byId[sel.slice(1)] || null) : null),
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    onFrame: () => {},
    bindDrag: () => {},
    isTrackSelected: () => false,
    fmtDb: (v) => String(v),
    fmtPan: (v) => String(v),
    markHeld: () => {},
    dbToFader: () => 0.5,
    faderToDb: () => 0,
    editBlocked: () => '',
    toast: () => {}, log: () => {},
  };
  const doc = {
    getElementById: (id) => byId[id] || null,
    querySelector: (sel) => (sel && sel[0] === '#' ? (byId[sel.slice(1)] || null) : null),
    querySelectorAll: () => [],
    createDocumentFragment: () => makeEl('frag'),
    addEventListener: () => {},
    body: makeEl('body'),
    activeElement: null,
  };
  doc.body.appendChild(viewSession);
  const ctx = vm.createContext({
    window: null, document: doc, HX,
    performance: { now: () => 1000 },
    setTimeout: () => 1, clearTimeout: () => {},
    requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
    ResizeObserver: class { observe() {} disconnect() {} },
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    navigator: {}, console,
  });
  ctx.window = ctx;
  vm.runInContext(src, ctx);
  HX.mountSession();
  return { HX };
}

(async () => {
  /* 1. Real clips.js export test */
  const clipsEnv = checkRealClipsExport();
  const hasExport = typeof clipsEnv.HX.isEmptySlotNoStop === 'function';
  let beforeSet = null, afterSetTrue = null, otherTrack = null, afterSetFalse = null;
  if (hasExport) {
    beforeSet = clipsEnv.HX.isEmptySlotNoStop('23271', 5);
    await clipsEnv.HX.setEmptyStopButton('23271', 5, true, { noUndo: true });
    afterSetTrue = clipsEnv.HX.isEmptySlotNoStop('23271', 5);
    otherTrack = clipsEnv.HX.isEmptySlotNoStop('130', 5);
    await clipsEnv.HX.setEmptyStopButton('23271', 5, false, { noUndo: true });
    afterSetFalse = clipsEnv.HX.isEmptySlotNoStop('23271', 5);
  }

  /* 2. cues.js app-state check when Engine 0.5.0 omits empty slots (no DOM!) */
  const appEnv = runCuesScenario('appState');
  await appEnv.poll(snapEngine050);
  await appEnv.HX.launchScene(5);
  const appRes = {
    stopping23271: appEnv.HX.cues.arrRec.stoppingAt['23271'],
    stopping130: appEnv.HX.cues.arrRec.stoppingAt['130'],
    queriedCount: appEnv.queriedSelectors.length,
  };

  /* 3. cues.js DOM last-resort fallback using real data-key selector */
  const domEnv = runCuesScenario('domFallback');
  await domEnv.poll(snapEngine050);
  await domEnv.HX.launchScene(5);
  const domRes = {
    stopping23271: domEnv.HX.cues.arrRec.stoppingAt['23271'],
    stopping130: domEnv.HX.cues.arrRec.stoppingAt['130'],
    queriedSelectors: domEnv.queriedSelectors,
  };

  console.log(JSON.stringify({
    clipsExport: { hasExport, beforeSet, afterSetTrue, otherTrack, afterSetFalse },
    appRes, domRes,
  }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        ce = r["clipsExport"]
        self.assertTrue(ce["hasExport"], f"clips.js must export HX.isEmptySlotNoStop: {ce}")
        self.assertFalse(ce["beforeSet"])
        self.assertTrue(ce["afterSetTrue"])
        self.assertFalse(ce["otherTrack"])
        self.assertFalse(ce["afterSetFalse"])
        # App-state detection works even when Engine 0.5.0 omits empty slots & no DOM exists
        self.assertNotIn("stopping23271", r["appRes"], r["appRes"])
        self.assertIsNotNone(r["appRes"].get("stopping130"), r["appRes"])
        self.assertGreater(r["appRes"]["stopping130"], 0)
        # DOM fallback uses real data-key selector (not dead data-track/data-slot)
        self.assertNotIn("stopping23271", r["domRes"], r["domRes"])
        self.assertIsNotNone(r["domRes"].get("stopping130"), r["domRes"])
        self.assertIn('.slot.no-stop[data-key="23271:5"]', r["domRes"]["queriedSelectors"])
        self.assertFalse(any("[data-track=" in s for s in r["domRes"]["queriedSelectors"]), r["domRes"]["queriedSelectors"])

    def test_r11_4_per_track_bta_while_scene_launch_queued_clears_overridden_and_allows_relaunch(self):
        """R11-4: Per-track BTA while a clip is in waiting_to_switch and another slot is queued
        (scene launch) must record ALL stopped/cancelled slots in trackBtaPendingStop so an early
        poll cannot wipe pending via diffSlotActive and leave the stopped track stuck in C.overridden
        at 1200ms, while real relaunches (local, cross-tab, or external slot outside the set) still
        show as playing."""
        script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const root = __ROOT__;

function makeClassList() {
  const s = new Set();
  return {
    add: (c) => s.add(c),
    remove: (c) => s.delete(c),
    toggle: (c, f) => { if (f === undefined) { if (s.has(c)) s.delete(c); else s.add(c); } else if (f) s.add(c); else s.delete(c); },
    contains: (c) => s.has(c),
  };
}

function makeTab(opts) {
  let scheduledPoll = null;
  let nextPollSnap = null;
  const bus = {};
  const broadcasts = [];
  const btnBta = { id: 'btnBackToArr', classList: makeClassList(), setAttribute: () => {}, getAttribute: () => null };
  const HX = {
    S: {
      session: {
        name: 'R114Test', path: '/tmp/r114', tempo: 120, meter: [4, 4], sampleRate: 48000, lengthBeats: 32,
        tracks: [
          { id: '23271', name: 'Loops', kind: 'audio', real: true, clips: [] },
        ],
        returns: [], master: { id: 'm', name: 'Master', isMaster: true },
      },
      ui: { view: 'session', backToArr: false },
      history: [], future: [], launched: {},
    },
    T: { playing: true, rec: false, sessionRec: false, beat: 4, anchorBeat: 4, anchorT: 1000 },
    engineSessionPath: '/tmp/r114',
    enginePid: 11401,
    mcp: {
      connected: true,
      has: (n) => ['cue_list', 'cue_launch', 'scene_launch', 'cue_stop'].includes(n),
      call: async (name) => {
        if (name === 'cue_list') return nextPollSnap;
        if (name === 'cue_stop') {
          if (opts.advance) opts.advance(7);
          return { ok: true };
        }
        return { ok: true };
      },
    },
    tabLeader: {
      id: opts.tabId || 'tab-1',
      isLeader: () => opts.isLeader !== false,
      broadcast: (msg) => {
        broadcasts.push(msg);
        if (opts.onBroadcast) opts.onBroadcast(msg);
      },
    },
    $: (sel) => (sel === '#btnBackToArr' ? btnBta : null),
    on: (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); },
    emit: (ev, d) => { (bus[ev] || []).forEach((fn) => fn(d)); },
    track: (id) => HX.S.session.tracks.find((t) => t.id === String(id)),
    toast: () => {}, log: () => {},
  };
  const DateProxy = Object.assign(function (...a) { return new Date(...a); }, { now: () => opts.clock() });
  const ctx = vm.createContext({
    window: null, document: { getElementById: () => null, querySelector: () => null },
    HX, Date: DateProxy, performance: { now: () => opts.clock() },
    setTimeout: (fn) => { scheduledPoll = fn; return 1; },
    clearTimeout: () => { scheduledPoll = null; },
    localStorage: { length: 0, key: () => null, getItem: () => null, setItem: () => {}, removeItem: () => {} },
    console,
  });
  ctx.window = ctx;
  vm.runInContext(fs.readFileSync(path.join(root, 'js/cues.js'), 'utf8'), ctx);
  return {
    HX, broadcasts, btnBta,
    poll: async (snap) => { nextPollSnap = snap; const fn = scheduledPoll; scheduledPoll = null; await fn(); },
  };
}

function makeSnap(sample, playingSlot, s0State, s1State, s1Queued, s2State) {
  return {
    sample, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{
      trackId: '23271', name: 'Loops', dataType: 'audio', playingSlot,
      slots: [
        { slot: 0, name: 'Loop 0', state: s0State, queued: false, quantize: 'none' },
        { slot: 1, name: 'Loop 1', state: s1State, queued: !!s1Queued, quantize: '2bars' },
        { slot: 2, name: 'Loop 2', state: s2State || 'stopped', queued: false, quantize: 'none' },
      ],
    }],
  };
}

(async () => {
  /* 1. Exact reviewer repro + two-tab sync: 23271:0 in waiting_to_switch + 23271:1 queued via scene launch */
  let now = 1000;
  let tab1 = null, tab2 = null;
  tab1 = makeTab({ tabId: 'tab-1', isLeader: true, clock: () => now, advance: (d) => { now += d; }, onBroadcast: (m) => tab2 && tab2.HX.emit('bta-sync', m) });
  tab2 = makeTab({ tabId: 'tab-2', isLeader: false, clock: () => now, advance: (d) => { now += d; }, onBroadcast: (m) => tab1 && tab1.HX.emit('bta-sync', m) });

  await tab1.poll(makeSnap(96000, 0, 'running', 'stopped', false));
  await tab2.poll(makeSnap(96000, 0, 'running', 'stopped', false));
  now = 1050;
  await tab1.HX.launchScene(1);
  now = 1100;
  const queuedSnap = makeSnap(100800, 0, 'waiting_to_switch', 'stopped', true);
  await tab1.poll(queuedSnap);
  await tab2.poll(queuedSnap);

  /* Click per-track BTA on 23271 */
  now = 1200;
  await tab1.HX.backToArrangement('23271'); // completes at 1207
  const rightAfterBta = {
    t1Ov: tab1.HX.cues.isTrackOverridden('23271'),
    t1Lit: tab1.btnBta.classList.contains('on'),
    t2Ov: tab2.HX.cues.isTrackOverridden('23271'),
    t2Lit: tab2.btnBta.classList.contains('on'),
  };

  /* Early pre-stop poll (+5ms after BTA completed) still reports slot 0 waiting_to_switch + slot 1 queued */
  now = 1212;
  const earlySnap = makeSnap(106176, 0, 'waiting_to_switch', 'stopped', true);
  await tab1.poll(earlySnap);
  await tab2.poll(earlySnap);
  const afterEarlyPoll = {
    t1Ov: tab1.HX.cues.isTrackOverridden('23271'),
    t1Playing: tab1.HX.cues.tracks['23271'].playingSlot,
    t1Lit: tab1.btnBta.classList.contains('on'),
    t2Ov: tab2.HX.cues.isTrackOverridden('23271'),
    t2Playing: tab2.HX.cues.tracks['23271'].playingSlot,
    t2Lit: tab2.btnBta.classList.contains('on'),
  };

  /* Real engine polls at +200ms and +1200ms report track fully stopped */
  now = 1407;
  const stoppedSnap1 = makeSnap(115536, -1, 'stopped', 'stopped', false);
  await tab1.poll(stoppedSnap1);
  await tab2.poll(stoppedSnap1);
  now = 2407; // +1200ms after BTA
  const stoppedSnap2 = makeSnap(163536, -1, 'stopped', 'stopped', false);
  await tab1.poll(stoppedSnap2);
  await tab2.poll(stoppedSnap2);
  const after1200ms = {
    t1Ov: tab1.HX.cues.isTrackOverridden('23271'),
    t1Playing: tab1.HX.cues.tracks['23271'].playingSlot,
    t1Lit: tab1.btnBta.classList.contains('on'),
    t2Ov: tab2.HX.cues.isTrackOverridden('23271'),
    t2Playing: tab2.HX.cues.tracks['23271'].playingSlot,
    t2Lit: tab2.btnBta.classList.contains('on'),
  };

  /* Real relaunch after stopped -> must show as playing & light BTA again */
  now = 2500;
  await tab1.HX.launch('23271', 1);
  now = 2540;
  await tab1.poll(makeSnap(169920, 1, 'stopped', 'running', false));
  await tab2.poll(makeSnap(169920, 1, 'stopped', 'running', false));
  const afterRelaunch = {
    t1Ov: tab1.HX.cues.isTrackOverridden('23271'),
    t1Playing: tab1.HX.cues.tracks['23271'].playingSlot,
    t1Lit: tab1.btnBta.classList.contains('on'),
    t2Ov: tab2.HX.cues.isTrackOverridden('23271'),
    t2Playing: tab2.HX.cues.tracks['23271'].playingSlot,
    t2Lit: tab2.btnBta.classList.contains('on'),
  };

  /* 2. External engine launch of slot 2 (outside {0, 1}) during pending window -> shows immediately */
  let nowExt = 1000;
  const tabExt = makeTab({ clock: () => nowExt, advance: (d) => { nowExt += d; } });
  await tabExt.poll(makeSnap(96000, 0, 'waiting_to_switch', 'stopped', true));
  await tabExt.HX.backToArrangement('23271'); // stops {0, 1} at 1007
  nowExt = 1060;
  await tabExt.poll(makeSnap(98880, 2, 'stopped', 'stopped', false, 'running'));
  const extLaunch = {
    ov: tabExt.HX.cues.isTrackOverridden('23271'),
    playing: tabExt.HX.cues.tracks['23271'].playingSlot,
    slot2State: tabExt.HX.cues.tracks['23271'].slots[2].state,
    lit: tabExt.btnBta.classList.contains('on'),
  };

  /* 3. Local relaunch of slot 0 (inside {0, 1}) during pending window -> shows immediately */
  let nowLoc = 1000;
  const tabLoc = makeTab({ clock: () => nowLoc, advance: (d) => { nowLoc += d; } });
  await tabLoc.poll(makeSnap(96000, 0, 'waiting_to_switch', 'stopped', true));
  await tabLoc.HX.backToArrangement('23271'); // stops {0, 1} at 1007
  nowLoc = 1060;
  await tabLoc.HX.launch('23271', 0);
  nowLoc = 1090;
  await tabLoc.poll(makeSnap(100320, 0, 'running', 'stopped', false));
  const locRelaunch = {
    ov: tabLoc.HX.cues.isTrackOverridden('23271'),
    playing: tabLoc.HX.cues.tracks['23271'].playingSlot,
    lit: tabLoc.btnBta.classList.contains('on'),
  };

  /* 4. BTA clicked right after launchScene(1) BEFORE any poll showed slot 1 queued -> still suppressed & cleared at 1200ms */
  let nowPre = 1000;
  const tabPre = makeTab({ clock: () => nowPre, advance: (d) => { nowPre += d; } });
  await tabPre.poll(makeSnap(96000, 0, 'running', 'stopped', false));
  nowPre = 1050;
  await tabPre.HX.launchScene(1); // NO poll before BTA!
  nowPre = 1060;
  await tabPre.HX.backToArrangement('23271'); // completes at 1067; captures {0, 1} via trackQueuedLaunchSlot
  nowPre = 1072;
  await tabPre.poll(makeSnap(99456, 0, 'waiting_to_switch', 'stopped', true));
  const preEarly = {
    ov: tabPre.HX.cues.isTrackOverridden('23271'),
    playing: tabPre.HX.cues.tracks['23271'].playingSlot,
    lit: tabPre.btnBta.classList.contains('on'),
  };
  nowPre = 2267; // +1200ms stopped
  await tabPre.poll(makeSnap(156816, -1, 'stopped', 'stopped', false));
  const pre1200 = {
    ov: tabPre.HX.cues.isTrackOverridden('23271'),
    playing: tabPre.HX.cues.tracks['23271'].playingSlot,
    lit: tabPre.btnBta.classList.contains('on'),
  };

  console.log(JSON.stringify({ rightAfterBta, afterEarlyPoll, after1200ms, afterRelaunch, extLaunch, locRelaunch, preEarly, pre1200 }));
})();
""".replace("__ROOT__", json.dumps(str(ROOT)))
        r = _run_node(script)
        # Right after BTA
        self.assertFalse(r["rightAfterBta"]["t1Ov"], r["rightAfterBta"])
        self.assertFalse(r["rightAfterBta"]["t1Lit"], r["rightAfterBta"])
        self.assertFalse(r["rightAfterBta"]["t2Ov"], r["rightAfterBta"])
        self.assertFalse(r["rightAfterBta"]["t2Lit"], r["rightAfterBta"])
        # Early pre-stop poll must NOT wipe pending or flash playing / re-override
        self.assertFalse(r["afterEarlyPoll"]["t1Ov"], r["afterEarlyPoll"])
        self.assertEqual(r["afterEarlyPoll"]["t1Playing"], -1, r["afterEarlyPoll"])
        self.assertFalse(r["afterEarlyPoll"]["t1Lit"], r["afterEarlyPoll"])
        self.assertFalse(r["afterEarlyPoll"]["t2Ov"], r["afterEarlyPoll"])
        self.assertEqual(r["afterEarlyPoll"]["t2Playing"], -1, r["afterEarlyPoll"])
        self.assertFalse(r["afterEarlyPoll"]["t2Lit"], r["afterEarlyPoll"])
        # At 1200ms with engine stopped: NOT overridden, BTA button NOT lit
        self.assertFalse(r["after1200ms"]["t1Ov"], r["after1200ms"])
        self.assertEqual(r["after1200ms"]["t1Playing"], -1, r["after1200ms"])
        self.assertFalse(r["after1200ms"]["t1Lit"], r["after1200ms"])
        self.assertFalse(r["after1200ms"]["t2Ov"], r["after1200ms"])
        self.assertEqual(r["after1200ms"]["t2Playing"], -1, r["after1200ms"])
        self.assertFalse(r["after1200ms"]["t2Lit"], r["after1200ms"])
        # Real relaunch after stopped shows as playing & lights BTA
        self.assertTrue(r["afterRelaunch"]["t1Ov"], r["afterRelaunch"])
        self.assertEqual(r["afterRelaunch"]["t1Playing"], 1, r["afterRelaunch"])
        self.assertTrue(r["afterRelaunch"]["t1Lit"], r["afterRelaunch"])
        self.assertTrue(r["afterRelaunch"]["t2Ov"], r["afterRelaunch"])
        self.assertEqual(r["afterRelaunch"]["t2Playing"], 1, r["afterRelaunch"])
        self.assertTrue(r["afterRelaunch"]["t2Lit"], r["afterRelaunch"])
        # External slot 2 (outside stopped set {0, 1}) immediately clears pending & shows playing
        self.assertTrue(r["extLaunch"]["ov"], r["extLaunch"])
        self.assertEqual(r["extLaunch"]["playing"], 2, r["extLaunch"])
        self.assertEqual(r["extLaunch"]["slot2State"], "running", r["extLaunch"])
        self.assertTrue(r["extLaunch"]["lit"], r["extLaunch"])
        # Local relaunch of slot 0 during pending window immediately shows playing
        self.assertTrue(r["locRelaunch"]["ov"], r["locRelaunch"])
        self.assertEqual(r["locRelaunch"]["playing"], 0, r["locRelaunch"])
        self.assertTrue(r["locRelaunch"]["lit"], r["locRelaunch"])
        # Pre-poll queued scene launch -> BTA still suppresses early poll and clears at 1200ms
        self.assertFalse(r["preEarly"]["ov"], r["preEarly"])
        self.assertEqual(r["preEarly"]["playing"], -1, r["preEarly"])
        self.assertFalse(r["preEarly"]["lit"], r["preEarly"])
        self.assertFalse(r["pre1200"]["ov"], r["pre1200"])
        self.assertEqual(r["pre1200"]["playing"], -1, r["pre1200"])
        self.assertFalse(r["pre1200"]["lit"], r["pre1200"])


if __name__ == "__main__":
    unittest.main()
