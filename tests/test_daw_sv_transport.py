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
        check=False,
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
  liveEngine: { kick: () => {}, rec: async (on) => { calls.push(['transport_set_record_enable', { enabled: on }]); } },
  mcp: {
    connected: true,
    tools: ['cue_list', 'cue_launch', 'scene_launch', 'cue_stop', 'cue_set_clip', 'cue_capture_to_arrangement', 'region_resize_samples', 'transport_play', 'transport_stop', 'transport_locate_sample'],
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

const sessStore = new Map();
const sessionStorage = {
  getItem: (k) => (sessStore.has(k) ? sessStore.get(k) : null),
  setItem: (k, v) => sessStore.set(k, String(v)),
  removeItem: (k) => sessStore.delete(k),
};
const ctx = {
  window: null,
  HX,
  els,
  calls,
  logs,
  toasts,
  sessionStorage,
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
  /* Verify app.js actually wires #btnBackToArr to HX.backToArrangement */
  const appSrc = fs.readFileSync(path.join(ROOT, 'js/app.js'), 'utf8');
  const appWired = /bindToggle\('btnBackToArr'[\s\S]*?HX\.backToArrangement\(\)/.test(appSrc);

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

  /* Click Back to Arrangement while clip is playing: MUST turn OFF immediately (no stuck .on!),
     NEVER stop transport, and ignore stale cue_list reply from before the click! */
  calls.length = 0;
  await HX.backToArrangement();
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
  /* Loop is ON at 8..16 AND insertBeat is 4 (in arrange host), playhead at 24, stopped:
     launching a Session clip MUST start from 24 (neither loop.start nor insertBeat) */
  HX.S.ui.view = 'arrange';
  HX.S.ui.insertBeat = 4;
  HX.S.session.loop = { on: true, start: 8, end: 16 };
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
    beforeLocateDone, finalOrder: order, graceBeforeResolve, graceAfterStopSent,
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
        # sent() must NOT shrink graceUntil below the 2000ms window set for locate
        self.assertGreaterEqual(r["graceAfterStopSent"], r["graceBeforeResolve"])
        # HX.play() waits behind in-flight locate(0)
        self.assertNotIn("play_sent", r["beforeLocateDone"])
        self.assertEqual(
            r["finalOrder"],
            ["cue_stop_sent:true", "cue_stop_done", "stop_sent", "stop_done", "locate_0_sent", "locate_done", "play_sent"],
        )

    def test_session_to_arrangement_recording_past_song_end_trims_and_loops(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  /* Track region captures and resizes */
  let nextReg = 1;
  const refreshed = [];
  HX.refreshRegions = async (tids) => { refreshed.push(tids.slice().sort()); };
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      /* Slot 0 is 4 beats (2.0s = 96000 samples at 120 BPM / 48 kHz); Slot 1 is 8 beats (4.0s = 192000 samples) */
      const lenSamples = args.slot === 0 ? 96000 : 192000;
      return {
        trackId: args.track_id,
        slot: args.slot,
        regionId: 'reg-' + (nextReg++),
        startSample: args.at_sample,
        lengthSamples: lenSamples,
        endSample: args.at_sample + lenSamples,
      };
    }
    return {};
  };

  /* Initial cue_list state (lengthBeats = 64; locate past end at beat 72 = 36s = 1728000 samples) */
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

  HX.locate(72); /* past original song end 64 */
  HX.toggleRec(); /* Arrangement Record ON */
  await HX.launchScene(0);

  /* Poll sees Scene 1 running at beat 72.5 (1728000 + 12000) */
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
  });

  /* Scene 1 loops for 8 beats (beats 72 -> 80 = 2 loops of 4-beat clip!), then Scene 2 launches at beat 80 (1920000 samples) */
  nowMs = 5000; /* anchorBeat=72, anchorT=1000 -> beat 80 */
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
  });

  /* Stop after 4 beats of Scene 2 (beat 84 = 2016000 samples): Scene 2 is 8 beats so it must be trimmed to 4 beats! */
  nowMs = 7000; /* anchorBeat=72 + (7000-1000)/1000 * 2 = 84 */
  const res = await HX.stop();

  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const resizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);
  console.log(JSON.stringify({
    res,
    captures,
    resizes,
    refreshed,
    lengthBeats: HX.S.session.lengthBeats,
  }));
})();
"""
        r = _run_node(script)
        # t1 & t2 each played 2 loops of slot 0 (1728000, 1824000) + 1 trimmed copy of slot 1 (1920000 -> trimmed to 2016000) = 6 captures
        self.assertEqual(r["res"]["written"], 6)
        self.assertEqual(sorted(r["res"]["trackIds"]), ["t1", "t2"])
        self.assertEqual(r["refreshed"], [["t1", "t2"]])
        self.assertGreaterEqual(r["lengthBeats"], 88)
        by_track = {"t1": [], "t2": []}
        for c in r["captures"]:
            by_track[c["track_id"]].append((c["slot"], c["at_sample"]))
        self.assertEqual(by_track["t1"], [(0, 1728000), (0, 1824000), (1, 1920000)])
        self.assertEqual(by_track["t2"], [(0, 1728000), (0, 1824000), (1, 1920000)])
        # Both slot-1 captures were trimmed to endSample 2016000 (4 beats played out of 8-beat clip)
        self.assertEqual(len(r["resizes"]), 2)
        for rz in r["resizes"]:
            self.assertEqual(rz["startSample"], 1920000)
            self.assertEqual(rz["endSample"], 2016000)

    def test_session_to_arrangement_recording_respects_punch_in_out_and_rec_off(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      return { trackId: args.track_id, slot: args.slot, regionId: 'r' + (nextReg++), startSample: args.at_sample, lengthSamples: 384000 };
    }
    return {};
  };
  HX.S.session.loop = { on: false, start: 8, end: 16 }; /* Punch window: beat 8 (192000) .. beat 16 (384000) */
  HX.T.punchIn = true; HX.T.punchOut = true;
  HX.cues.apply({
    sample: 96000, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: [
      { slot: 0, name: 'Gtr 1', state: 'stopped', quantize: 'bar', lengthSeconds: 8.0, beats: 16, followAction: 'none' },
    ] }],
  });
  HX.locate(4); /* beat 4 = 96000 samples */
  HX.toggleRec();
  await HX.launch('t2', 0);
  nowMs = 1500;
  HX.cues.apply({
    sample: 120000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't2', name: 'Guitar', dataType: 'audio', playingSlot: 0, slots: [
      { slot: 0, name: 'Gtr 1', state: 'running', quantize: 'bar', lengthSeconds: 8.0, beats: 16, positionFraction: 0.0625, followAction: 'none' },
    ] }],
  });
  /* Turn Arrangement Record OFF at beat 20 (480000) while still rolling: flushes immediately clamped to [8..16] */
  nowMs = 9000; /* beat 4 + 8s*2 = 20 */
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
        self.assertEqual(r["captures"], [{"track_id": "t2", "slot": 0, "at_sample": 192000}])
        self.assertEqual(r["resizes"], [{"regionId": "r1", "startSample": 192000, "endSample": 384000}])

    def test_session_to_arrangement_midi_capture_never_loops_backwards_on_stale_start_sample(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  let nextReg = 1;
  HX.refreshRegions = async () => {};
  ctx._onMcp = (name, args) => {
    if (name === 'cue_capture_to_arrangement') {
      /* Simulate Ardour MIDI region reporting an earlier startSample than at_sample */
      return { trackId: args.track_id, slot: args.slot, regionId: 'm' + (nextReg++), startSample: 1738302, lengthSamples: 866603 };
    }
    return {};
  };
  HX.cues.apply({
    sample: 23311698, sampleRate: 48000, rolling: false, scenes: 8,
    tracks: [{ trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: -1, slots: [
      { slot: 0, name: 'Drums 1', state: 'stopped', quantize: 'bar', beats: 32, followAction: 'again' },
    ] }],
  });
  HX.locate(72);
  HX.toggleRec();
  await HX.launch('t1', 0);
  nowMs = 1250;
  HX.cues.apply({
    sample: 1740000, sampleRate: 48000, rolling: true, scenes: 8,
    tracks: [{ trackId: 't1', name: 'Drums', dataType: 'midi', playingSlot: 0, slots: [
      { slot: 0, name: 'Drums 1', state: 'running', quantize: 'bar', beats: 32, positionFraction: 0.01, followAction: 'again' },
    ] }],
  });
  nowMs = 3000; /* 4 beats played (< 32 beats) */
  const res = await HX.stop();
  const captures = calls.filter((c) => c[0] === 'cue_capture_to_arrangement').map((c) => c[1]);
  const resizes = calls.filter((c) => c[0] === 'region_resize_samples').map((c) => c[1]);
  console.log(JSON.stringify({ written: res.written, captures, resizes }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["written"], 1)
        self.assertEqual(len(r["captures"]), 1)
        self.assertEqual(r["captures"][0]["at_sample"], 1728000)
        self.assertEqual(len(r["resizes"]), 1)
        self.assertEqual(r["resizes"][0]["startSample"], 1728000)


if __name__ == "__main__":
    unittest.main()
