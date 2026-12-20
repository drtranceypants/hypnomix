"""Master-bus fade-out warning when extending a song (js/automation.js, js/regions.js, js/arrange.js).

Covers:
1. Detecting an active Master gain/fader/volume fade-out (play/touch/latch, <= -40 dB or -inf) with exact bar/beat/sec.
2. Warning (toast with Show Master fade-out action, HX.info, and 'master-fadeout-warning' event) when placing,
   pasting, moving, duplicating, looping, importing, or recording regions into the silent region after a Master fade-out.
3. No false warnings before the fade-out, on manual/inactive lanes, on shallow dips (-3 dB), or on mid-song dips
   that return to audible level.
4. Lazy loading of Master automation via HX.auto.loadTrack(master.id) when connected, read-only Master lane inspection
   via showMasterFadeout(), and undoable / refusal-aware liftMasterFadeout().
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var document = window.document || {
  documentElement: { classList: { toggle: function () {} }, style: { setProperty: function () {} }, dataset: { theme: 'dark' } },
  body: { contains: function () { return false; }, append: function () {}, style: {} },
  activeElement: null,
  addEventListener: function () {},
  querySelector: function () { return null; },
  getElementById: function () { return null; }
};
var localStorage = { getItem: function () { return null; }, setItem: function () {} };
var handlers = {}, emitted = [], located = [], commits = [], toasts = [], toastOpts = [], infos = [], mcpCalls = [], scrolledMaster = 0, scrolledBeats = [];

function makeNode(tag) {
  var classes = {}, attrs = {}, listeners = {};
  var el = {
    tagName: String(tag || 'DIV').toUpperCase(),
    style: {},
    dataset: {},
    kids: [],
    hidden: false,
    clientWidth: 800,
    clientHeight: 400,
    scrollTop: 0,
    scrollHeight: 400,
    classList: {
      toggle: function (c, on) { classes[c] = on === undefined ? !classes[c] : !!on; },
      add: function (c) { classes[c] = true; },
      remove: function (c) { classes[c] = false; },
      contains: function (c) { return !!classes[c]; }
    },
    setAttribute: function (k, v) { attrs[k] = String(v); },
    getAttribute: function (k) { return attrs[k]; },
    toggleAttribute: function () {},
    append: function () { for (var i = 0; i < arguments.length; i++) el.kids.push(arguments[i]); },
    querySelector: function () { return null; },
    querySelectorAll: function () { return []; },
    closest: function () { return null; },
    contains: function () { return false; },
    getBoundingClientRect: function () { return { left: 0, top: 0, right: 800, bottom: 400, width: 800, height: 400 }; },
    getContext: function () {
      return {
        save: function () {}, restore: function () {}, clearRect: function () {}, fillRect: function () {},
        strokeRect: function () {}, beginPath: function () {}, closePath: function () {}, moveTo: function () {},
        lineTo: function () {}, fill: function () {}, stroke: function () {}, fillText: function () {},
        setLineDash: function () {}, setTransform: function () {}
      };
    },
    addEventListener: function (ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
    removeEventListener: function (ev, fn) {
      if (!listeners[ev]) return;
      listeners[ev] = listeners[ev].filter(function (f) { return f !== fn; });
    },
    _listeners: listeners,
    _attrs: attrs,
    _classes: classes
  };
  return el;
}

var tr1 = {
  id: 't1', name: 'Lead Vocal', kind: 'audio', role: 'vocal', real: true, color: '#c84',
  faderDb: 0, pan: 0, mute: false, solo: false, arm: false, height: 60, sends: [], devices: [], autoShown: [],
  clips: [{ id: 'c1', name: 'Verse', kind: 'audio', start: 0, len: 16, fadeIn: 0, fadeOut: 0, gainDb: 0, real: true, pos: 0, lenS: 384000 }]
};
var tr2 = {
  id: 't2', name: 'Drums', kind: 'audio', role: 'drums', real: true, color: '#4af',
  faderDb: 0, pan: 0, mute: false, solo: false, arm: false, height: 60, sends: [], devices: [], autoShown: [],
  clips: [{ id: 'c2', name: 'Beat', kind: 'audio', start: 0, len: 16, fadeIn: 0, fadeOut: 0, gainDb: 0, real: true, pos: 0, lenS: 384000 }]
};
var master = {
  id: 'm1', name: 'Master', kind: 'master', role: 'master', isMaster: true, real: true, color: '#bdb6aa',
  faderDb: 0, pan: 0, mute: false, solo: false, arm: false, height: 48, sends: [], devices: [], clips: [], autoShown: []
};

var HX = window.HX = {
  S: {
    session: {
      name: 'FadeoutTest', tempo: 120, sampleRate: 48000, meter: [4, 4], lengthBeats: 128,
      loop: { on: false, start: 0, end: 16 }, sections: [], locators: [],
      tracks: [tr1, tr2], returns: [], master: master
    },
    ui: { view: 'arrange', zoom: 10, scrollX: 0, trackId: 't1', clipId: 'c1', grid: 'adaptive', snap: true, triplet: false, timeSel: null, trackSel: ['t1'], clipSel: ['c1'] },
    history: [], future: [], log: [], findings: [], clipboard: null
  },
  T: { playing: false, recording: false },
  PEAK_RES: 48,
  STUDIO_COLORS: ['#c84', '#4af'],
  $: function () { return null; },
  h: function (sel, attrs) {
    var el = makeNode(sel);
    el.attrs = attrs || {};
    for (var i = 2; i < arguments.length; i++) {
      [].concat(arguments[i]).forEach(function (k) { if (k != null && k !== false) el.kids.push(k); });
    }
    return el;
  },
  on: function (ev, f) { (handlers[ev] = handlers[ev] || []).push(f); },
  emit: function (ev, payload) {
    emitted.push({ ev: ev, payload: payload });
    (handlers[ev] || []).forEach(function (f) { f(payload); });
  },
  onFrame: function () {},
  log: function () {},
  css: function () { return '#888'; },
  hash: function () { return 1; },
  fitCanvas: function (cv, w, h) { return cv.getContext(); },
  watchVisible: function () {},
  unwatchVisible: function () {},
  isVisible: function () { return false; },
  drawMeterIfChanged: function () {},
  markHeld: function () {},
  bindDrag: function () {},
  dragY: function () {},
  isTrackSelected: function (id) { return id === HX.S.ui.trackId; },
  isClipSelected: function (id) { return (HX.S.ui.clipSel || []).includes(id); },
  selectedClipIds: function () { return (HX.S.ui.clipSel || []).slice(); },
  setSelectedClips: function (ids, tid) {
    HX.S.ui.clipSel = (ids || []).slice();
    HX.S.ui.clipId = HX.S.ui.clipSel[0] || null;
    if (tid) HX.S.ui.trackId = tid;
  },
  editBlocked: function () { return ''; },
  mcp: {
    connected: false,
    tools: ['automation_list', 'automation_get', 'automation_write', 'automation_clear', 'automation_set_state', 'tempo_get_map'],
    has: function (t) { return this.tools.includes(t); },
    call: function (tool, args) { mcpCalls.push({ tool: tool, args: args }); return Promise.resolve({ ok: true }); },
    trackRegions: function () { return Promise.resolve({ regions: [] }); }
  },
  api: { inApp: false, post: function () { return Promise.resolve({}); } },
  arrange: { dirty: false },
  track: function (id) {
    if (HX.S.session.master && HX.S.session.master.id === id) return HX.S.session.master;
    return HX.S.session.tracks.find(function (x) { return x.id === id; }) || null;
  },
  allTracks: function () { return HX.S.session.tracks.concat(HX.S.session.returns, [HX.S.session.master]).filter(Boolean); },
  findClip: function (clipId) {
    var all = HX.allTracks();
    for (var i = 0; i < all.length; i++) {
      var c = (all[i].clips || []).find(function (x) { return x.id === clipId; });
      if (c) return { track: all[i], clip: c };
    }
    return null;
  },
  select: function (tid, cid) {
    if (tid) HX.S.ui.trackId = tid;
    if (cid !== undefined) { HX.S.ui.clipId = cid; HX.S.ui.clipSel = cid ? [cid] : []; }
  },
  locate: function (b) { located.push(b); },
  pos: function () { return 8; },
  toast: function (m, ms, opts) { toasts.push(m); toastOpts.push(opts || null); },
  info: function (m) { infos.push(m); },
  modalOpen: function () { return false; },
  renderArrangeHeaders: function () {},
  setAuto: function (tid, map) {
    var t = HX.track(tid);
    if (!t) return;
    t.auto = Object.assign({}, t.auto || {}, map);
  },
  scrollArrangeToMaster: function () { scrolledMaster++; },
  scrollToBeat: function (b) { scrolledBeats.push(b); },
  clamp: function (v, a, b) { return v < a ? a : v > b ? b : v; },
  dbToGain: function (db) { return db <= -192 ? 0 : Math.pow(10, db / 20); },
  secToBeats: function (s) { return (s * HX.S.session.tempo) / 60; },
  beatsToSec: function (b) { return (b * 60) / HX.S.session.tempo; },
  fmtDb: function (d) { return d <= -120 ? '-∞' : (Math.round(d * 10) / 10).toFixed(1); },
  fmtPan: function (p) { return String(p); },
  bbtStr: function (b) { return (Math.floor(b / 4) + 1) + '. 1. 1'; },
  commit: function (label, ops) {
    commits.push({ label: label, ops: ops });
    ops.forEach(function (op) {
      var hd = HX.opHandlers && HX.opHandlers[op.param];
      if (hd && hd.apply) hd.apply(op, op.after);
    });
    HX.emit('edit', { label: label, ops: ops });
    return Promise.resolve();
  },
  setLocal: function (op, v) {
    var hd = HX.opHandlers && HX.opHandlers[op.param];
    if (hd && hd.apply) hd.apply(op, v);
  }
};
HX.dbToPos = function (db) { var g = HX.dbToGain(db); return g === 0 ? 0 : Math.pow((6 * Math.log2(g) + 192) / 198, 8); };
HX.posToDb = function (pos) { if (pos <= 0) return -193; var g = Math.pow(2, (Math.pow(pos, 1 / 8) * 198 - 192) / 6); return 20 * Math.log10(g); };
HX.tv = {
  DEF: 60, MIN: 24, MAX: 180, MASTER_DEF: 48, MINI: 16,
  tier: function () { return 'm'; },
  clampH: function (h) { return h; },
  set: function () { return false; },
  setAll: function () { return false; },
  reset: function () { return false; },
  save: function () {},
  tracks: function () { return HX.allTracks(); },
  nudgeAll: function () { return false; },
  keyHeight: function () { return null; }
};
"""


def run_js(case, body, scripts=("automation.js",)):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    parts = [STANDINS]
    for name in scripts:
        parts.append((DAW / "js" / name).read_text(encoding="utf-8"))
    parts.append(body)
    src = "\n".join(parts)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class MasterFadeoutDetection(unittest.TestCase):
    def test_warns_at_exact_fade_bar_and_skips_safe_or_inactive_cases(self):
        r = run_js(self, r"""
var A = HX.auto;
HX.emit('session');

/* Case 1: Master gain lane in 'play' state fading 0 dB -> -70 dB ending at bar 17 (beat 64 = 32 s at 120 BPM) */
A.data.m1 = {
  facts: { trackId: 'm1', trackName: 'Master', isMaster: true },
  controls: [{ control: 'gain', name: 'Fader', unit: 'dB', current: 0, points: 3, state: 'play' }],
  lanes: { gain: { points: [{ t: 0, v: 0 }, { t: 30, v: 0 }, { t: 32, v: -70 }], state: 'play', curveStyle: 'scurve' } }
};
var fadeBeat = A.findMasterFadeoutBeat();

/* Bar 21 (beat 80..88): triggers conflict + toast + info + event */
var conflictBar21 = A.checkMasterFadeoutConflict(80, 88);
var warnBar21 = A.warnIfAfterMasterFadeout(80, 8);

/* Bar 5 (beat 16..24): BEFORE bar 17 -> NO warning */
var preToastCount = toasts.length;
var conflictBar5 = A.checkMasterFadeoutConflict(16, 24);
var warnBar5 = A.warnIfAfterMasterFadeout(16, 8);

/* Bar 13..17 (beat 48..64): ends right at fade-out completion -> NO false warning */
var conflictAtEdge = A.checkMasterFadeoutConflict(48, 64);

/* Bar 16..18 (beat 60..68): starts before fade-out and extends past bar 17 -> triggers warning */
var conflictStraddle = A.checkMasterFadeoutConflict(60, 68);

/* Case 2: Inactive/manual Master gain lane -> NO warning */
A.data.m1.lanes.gain.state = 'manual';
var manualConflict = A.checkMasterFadeoutConflict(80, 88);

/* Case 3: Shallow dip (-3 dB) in 'play' state -> NO warning */
A.data.m1.lanes.gain = { points: [{ t: 0, v: 0 }, { t: 30, v: 0 }, { t: 32, v: -3 }], state: 'play', curveStyle: 'scurve' };
var shallowConflict = A.checkMasterFadeoutConflict(80, 88);

/* Case 4: Mid-song dip to -70 dB that comes back up to 0 dB -> NO warning */
A.data.m1.lanes.gain = { points: [{ t: 0, v: 0 }, { t: 10, v: -70 }, { t: 12, v: 0 }, { t: 32, v: 0 }], state: 'play', curveStyle: 'scurve' };
var midDipConflict = A.checkMasterFadeoutConflict(80, 88);

/* Case 5: Dense S-curve fade to -inf (null) at bar 17 with flat tail out to bar 25 -> fadeBar still 17 */
A.data.m1.lanes.gain = {
  points: [{ t: 0, v: 0 }].concat(A.sCurve([{ t: 28, v: 0 }, { t: 32, v: -70 }])).concat([{ t: 48, v: -70 }]),
  state: 'latch',
  curveStyle: 'scurve'
};
var sCurveConflict = A.checkMasterFadeoutConflict(80, 88);

/* Case 6: 'fader' / 'volume' control alias + null (-inf) endDb */
A.data.m1.lanes = { fader: { points: [{ t: 0, v: 0 }, { t: 30, v: 0 }, { t: 32, v: null }], state: 'touch', curveStyle: 'linear' } };
var aliasConflict = A.checkMasterFadeoutConflict(80, 84);

var events = emitted.filter(function (e) { return e.ev === 'master-fadeout-warning'; }).map(function (e) { return e.payload; });
print(JSON.stringify({
  fadeBeat: fadeBeat,
  conflictBar21: conflictBar21,
  warnBar21: warnBar21,
  toast: toasts[0] || null,
  actionLabel: toastOpts[0] && toastOpts[0].action && toastOpts[0].action.label,
  info: infos[0] || null,
  events: events,
  conflictBar5: conflictBar5,
  warnBar5: warnBar5,
  noExtraToastOnBar5: toasts.length === preToastCount,
  conflictAtEdge: conflictAtEdge,
  conflictStraddle: conflictStraddle,
  manualConflict: manualConflict,
  shallowConflict: shallowConflict,
  midDipConflict: midDipConflict,
  sCurveConflict: sCurveConflict,
  aliasConflict: aliasConflict
}));
""")
        self.assertEqual(r["fadeBeat"], 64)
        self.assertEqual(r["conflictBar21"]["fadeBar"], 17)
        self.assertEqual(r["conflictBar21"]["fadeBeat"], 64)
        self.assertEqual(r["conflictBar21"]["fadeSec"], 32)
        self.assertEqual(r["conflictBar21"]["endDb"], -70)
        self.assertEqual(r["conflictBar21"]["trackId"], "m1")
        self.assertEqual(r["conflictBar21"]["control"], "gain")
        self.assertEqual(r["warnBar21"]["fadeBar"], 17)
        self.assertIn("bar 17", r["toast"])
        self.assertIn("silent", r["toast"])
        self.assertEqual(r["actionLabel"], "Move fade to the new end")
        self.assertIn("bar 17", r["info"])
        self.assertEqual(len(r["events"]), 1)
        self.assertEqual(r["events"][0]["fadeBar"], 17)

        self.assertIsNone(r["conflictBar5"])
        self.assertIsNone(r["warnBar5"])
        self.assertTrue(r["noExtraToastOnBar5"])
        self.assertIsNone(r["conflictAtEdge"])
        self.assertIsNotNone(r["conflictStraddle"])
        self.assertEqual(r["conflictStraddle"]["fadeBar"], 17)

        self.assertIsNone(r["manualConflict"])
        self.assertIsNone(r["shallowConflict"])
        self.assertIsNone(r["midDipConflict"])

        self.assertIsNotNone(r["sCurveConflict"])
        self.assertEqual(r["sCurveConflict"]["fadeBar"], 17)
        self.assertIsNotNone(r["aliasConflict"])
        self.assertEqual(r["aliasConflict"]["control"], "fader")
        self.assertIsNone(r["aliasConflict"]["endDb"])
        self.assertEqual(r["aliasConflict"]["fadeBar"], 17)

    def test_lazy_load_show_master_lane_and_lift_master_fadeout(self):
        r = run_js(self, r"""
var A = HX.auto;
HX.mcp.connected = true;
HX.mcp.call = function (tool, args) {
  mcpCalls.push({ tool: tool, args: args });
  if (tool === 'automation_list') {
    return Promise.resolve({
      trackId: 'm1', trackName: 'Master', isMaster: true,
      controls: [{ control: 'gain', name: 'Fader', unit: 'dB', current: 0, points: 3, state: 'play' }]
    });
  }
  if (tool === 'automation_get') {
    return Promise.resolve({
      state: 'play',
      pointList: [{ time: 0, value: 0 }, { time: 30, value: 0 }, { time: 32, value: -70 }]
    });
  }
  return Promise.resolve({ ok: true });
};

/* Initially Master lane is not in A.data; warnIfAfterMasterFadeout triggers lazy loadTrack and emits asynchronously */
var syncRes = A.warnIfAfterMasterFadeout(80, 8);

new Promise(function (ok) {
  var k = 0;
  (function spin() {
    var evs = emitted.filter(function (e) { return e.ev === 'master-fadeout-warning'; });
    if (evs.length || ++k > 40) ok();
    else Promise.resolve().then(spin);
  })();
}).then(async function () {
  var asyncEv = emitted.filter(function (e) { return e.ev === 'master-fadeout-warning'; });
  var cachedBeat = A.findMasterFadeoutBeat();

  /* setMode(true) must NOT turn on master.autoShown (keeps toggle-all automation clean) */
  A.setMode(true);
  var masterShownAfterSetMode = master.autoShown.slice();
  A.setMode(false);

  /* Clicking one-click 'Move fade to the new end' on writable Master extends the fade-out directly */
  var act = toastOpts[0] && toastOpts[0].action;
  if (act && act.onClick) await act.onClick();
  var afterOneClickBeat = A.findMasterFadeoutBeat();
  var afterOneClickConflict = A.checkMasterFadeoutConflict(80, 88);

  /* Put back fade at bar 17 and verify showMasterFadeout reveals the Master lane in Arrangement */
  A.data.m1.lanes.gain.points = [{ t: 0, v: 0 }, { t: 30, v: 0 }, { t: 32, v: -70 }];
  A.showMasterFadeout('gain');
  var shownRows = A.rows(master, 100);
  var shownHeaders = A.headers(master);

  /* When Master carries non-vocals (busRefusal), warning offers 'Show Master fade-out' and liftMasterFadeout refuses cleanly */
  A.data.m1.carries = { level: 'Master carries Drums, not only vocals: its fader is never automated' };
  A.warnIfAfterMasterFadeout(80, 8, { noDedupe: true });
  var refusedActionLabel = toastOpts[toastOpts.length - 1] && toastOpts[toastOpts.length - 1].action && toastOpts[toastOpts.length - 1].action.label;
  var blockedLift = await A.liftMasterFadeout(96);

  /* Check on save ('saved' event): warns if existing session clips extend past fade-out */
  A.data.m1.carries = null;
  tr1.clips = [{ id: 'c_late', name: 'Late Outro', kind: 'audio', start: 80, len: 8, fadeIn: 0, fadeOut: 0, gainDb: 0, real: true }];
  var beforeSaveWarns = emitted.filter(function (e) { return e.ev === 'master-fadeout-warning'; }).length;
  HX.emit('saved');
  var afterSaveWarns = emitted.filter(function (e) { return e.ev === 'master-fadeout-warning'; }).length;

  /* When writable (no busRefusal), liftMasterFadeout extends fade-out past targetEndBeat as 1 undoable commit */
  var okExtend = await A.liftMasterFadeout(96);
  var conflictAtBar21AfterExtend = A.checkMasterFadeoutConflict(80, 88);
  var newFadeBeat = A.findMasterFadeoutBeat();

  /* liftMasterFadeout() without targetEndBeat restores level to 0 dB */
  var okRestore = await A.liftMasterFadeout();
  var afterRestoreBeat = A.findMasterFadeoutBeat();

  /* Bus track fade-out (group/return bus below -40 dB) also triggers conflict */
  var bus = { id: 'b1', name: 'Music Bus', kind: 'bus', isBus: true, real: true, clips: [], autoShown: [] };
  HX.S.session.returns.push(bus);
  A.data.b1 = {
    facts: { trackId: 'b1', trackName: 'Music Bus', isBus: true },
    controls: [{ control: 'gain', name: 'Fader', unit: 'dB', current: 0, points: 3, state: 'play' }],
    lanes: { gain: { points: [{ t: 0, v: 0 }, { t: 30, v: 0 }, { t: 32, v: -55 }], state: 'play', curveStyle: 'linear' } }
  };
  var busConflict = A.checkMasterFadeoutConflict(80, 88);

  print(JSON.stringify({
    syncRes: syncRes,
    asyncWarnCount: asyncEv.length,
    asyncBar: asyncEv[0] && asyncEv[0].payload.fadeBar,
    cachedBeat: cachedBeat,
    masterShownAfterSetMode: masterShownAfterSetMode,
    masterAutoShown: master.autoShown,
    afterOneClickBeat: afterOneClickBeat,
    afterOneClickConflict: afterOneClickConflict,
    refusedActionLabel: refusedActionLabel,
    beforeSaveWarns: beforeSaveWarns,
    afterSaveWarns: afterSaveWarns,
    busConflictTrackId: busConflict && busConflict.trackId,
    shownRowsCount: shownRows.length,
    shownHeadersCount: shownHeaders.length,
    scrolledMaster: scrolledMaster,
    scrolledBeats: scrolledBeats,
    blockedLift: blockedLift,
    okExtend: okExtend && okExtend.ok,
    conflictAtBar21AfterExtend: conflictAtBar21AfterExtend,
    newFadeBeat: newFadeBeat,
    okRestore: okRestore && okRestore.ok,
    afterRestoreBeat: afterRestoreBeat,
    commitCount: commits.length
  }));
});
""")
        self.assertIsNone(r["syncRes"])
        self.assertEqual(r["asyncWarnCount"], 1)
        self.assertEqual(r["asyncBar"], 17)
        self.assertEqual(r["cachedBeat"], 64)
        self.assertEqual(r["masterShownAfterSetMode"], [])
        self.assertEqual(r["masterAutoShown"], ["gain"])
        self.assertGreaterEqual(r["afterOneClickBeat"], 88)
        self.assertIsNone(r["afterOneClickConflict"])
        self.assertEqual(r["refusedActionLabel"], "Show Master fade-out")
        self.assertEqual(r["afterSaveWarns"], r["beforeSaveWarns"] + 1)
        self.assertEqual(r["busConflictTrackId"], "b1")
        self.assertEqual(r["shownRowsCount"], 1)
        self.assertEqual(r["shownHeadersCount"], 1)
        self.assertGreaterEqual(r["scrolledMaster"], 1)
        self.assertEqual(r["scrolledBeats"][0], 56)
        self.assertFalse(r["blockedLift"]["ok"])
        self.assertTrue(r["blockedLift"]["blocked"])
        self.assertTrue(r["blockedLift"]["shown"])
        self.assertTrue(r["okExtend"])
        self.assertIsNone(r["conflictAtBar21AfterExtend"])
        self.assertGreaterEqual(r["newFadeBeat"], 96)
        self.assertTrue(r["okRestore"])
        self.assertIsNone(r["afterRestoreBeat"])
        self.assertEqual(r["commitCount"], 3)


class ArrangementAndRegionHooks(unittest.TestCase):
    def test_paste_duplicate_move_nudge_refresh_and_import_hooks(self):
        r = run_js(self, r"""
var A = HX.auto;
HX.emit('session');
A.data.m1 = {
  facts: { trackId: 'm1', trackName: 'Master', isMaster: true },
  controls: [{ control: 'gain', name: 'Fader', unit: 'dB', current: 0, points: 3, state: 'play' }],
  lanes: { gain: { points: [{ t: 0, v: 0 }, { t: 30, v: 0 }, { t: 32, v: -70 }], state: 'play', curveStyle: 'scurve' } }
};

var warnCount = function () { return emitted.filter(function (e) { return e.ev === 'master-fadeout-warning'; }).length; };

/* 1. Paste BEFORE bar 17 (bar 5 = beat 16) -> NO warning */
HX.copyClip('c1');
HX.pasteClip('t1', 16);
var afterSafePaste = warnCount();

/* 2. Paste AFTER bar 17 (bar 21 = beat 80) -> triggers warning at bar 17 */
HX.pasteClip('t1', 80);
var afterLatePaste = warnCount();
var pasteWarnToast = toasts[toasts.length - 1];

/* 3. Duplicate Time Selection extending past bar 17 -> triggers warning */
HX.S.ui.timeSel = { start: 48, end: 64, trackIds: ['t1'] };
tr1.clips.push({ id: 'c_pre', name: 'Pre', kind: 'audio', start: 48, len: 16, fadeIn: 0, fadeOut: 0, gainDb: 0 });
HX.duplicateTimeSelection();
var afterDupTimeSel = warnCount();

/* 4. HX.duplicateClip extending a clip from bar 13..17 out to bar 17..21 -> triggers warning */
HX.S.ui.timeSel = null;
HX.duplicateClip('c_pre');
var afterDupClip = warnCount();

/* 5. Nudge clip right past bar 17 -> triggers warning */
tr1.clips.push({ id: 'c_edge', name: 'Edge', kind: 'audio', start: 56, len: 8, fadeIn: 0, fadeOut: 0, gainDb: 0 });
HX.select('t1', 'c_edge');
HX.nudgeClip(1, false);
var afterNudge = warnCount();

/* 6. Duplicate Time via time_ops.js (Duplicate Time) extending past bar 17 -> triggers warning */
HX.S.session.loop = { on: true, start: 48, end: 64 };
HX.timeOps.duplicateTime();
var afterTimeOpDup = warnCount();

/* 7. refreshRegions discovers a new recorded region extending past previous song end & Master fade-out -> triggers warning */
HX.mcp.connected = true;
tr1.clips = [{ id: 'c1', name: 'Verse', kind: 'audio', start: 0, len: 16, fadeIn: 0, fadeOut: 0, gainDb: 0, real: true, pos: 0, lenS: 384000 }];
tr2.clips = [];
HX.mcp.trackRegions = function (id) {
  if (id === 't1') {
    return Promise.resolve({
      regions: [
        { regionId: 'c1', name: 'Verse', type: 'audio', startSample: 0, lengthSamples: 384000 },
        { regionId: 'rec1', name: 'Vocal Take 2', type: 'audio', startSample: 1920000, lengthSamples: 384000 }
      ]
    });
  }
  return Promise.resolve({ regions: [] });
};
HX.refreshRegions(['t1']).then(async function () {
  var afterRefreshRec = warnCount();
  /* Calling refreshRegions with fromUndo: true must NOT fire a false warning */
  await HX.refreshRegions(['t1'], { fromUndo: true });
  var afterUndoRefresh = warnCount();

  /* 8. importAudio past Master fade-out triggers warning */
  HX.loadFromEngine = async function () {
    tr1.clips.push({ id: 'imp1', name: 'Outro', kind: 'audio', start: 80, len: 16, fadeIn: 0, fadeOut: 0, gainDb: 0, real: true });
  };
  HX.mcp.call = function (tool, args) {
    if (tool === 'session_import_audio') return Promise.resolve({ imported: ['/tmp/outro.wav'], failed: [] });
    return Promise.resolve({ ok: true });
  };
  await HX.importAudio(['/tmp/outro.wav'], { trackId: 't1', beat: 80 });
  var afterImport = warnCount();

  print(JSON.stringify({
    afterSafePaste: afterSafePaste,
    afterLatePaste: afterLatePaste,
    pasteWarnToast: pasteWarnToast,
    afterDupTimeSel: afterDupTimeSel,
    afterDupClip: afterDupClip,
    afterNudge: afterNudge,
    afterTimeOpDup: afterTimeOpDup,
    afterRefreshRec: afterRefreshRec,
    afterUndoRefresh: afterUndoRefresh,
    afterImport: afterImport
  }));
});
""", scripts=("timemap.js", "tempogrid.js", "regions.js", "arrange.js", "time_ops.js", "automation.js"))
        self.assertEqual(r["afterSafePaste"], 0)
        self.assertEqual(r["afterLatePaste"], 1)
        self.assertIn("bar 17", r["pasteWarnToast"])
        self.assertEqual(r["afterDupTimeSel"], 2)
        self.assertEqual(r["afterDupClip"], 3)
        self.assertEqual(r["afterNudge"], 4)
        self.assertEqual(r["afterTimeOpDup"], 5)
        self.assertEqual(r["afterRefreshRec"], 6)
        self.assertEqual(r["afterUndoRefresh"], 6)
        self.assertEqual(r["afterImport"], 7)

    def test_pointer_drag_move_and_trim_right_in_arrange_trigger_warning(self):
        r = run_js(self, r"""
var A = HX.auto;
var ResizeObserver = function () { return { observe: function () {}, disconnect: function () {} }; };
var viewEl = makeNode('div');
HX.$ = function (sel) { return sel === '#viewArrange' ? viewEl : null; };
HX.emit('session');
A.data.m1 = {
  facts: { trackId: 'm1', trackName: 'Master', isMaster: true },
  controls: [{ control: 'gain', name: 'Fader', unit: 'dB', current: 0, points: 3, state: 'play' }],
  lanes: { gain: { points: [{ t: 0, v: 0 }, { t: 30, v: 0 }, { t: 32, v: -70 }], state: 'play', curveStyle: 'scurve' } }
};

var warnCount = function () { return emitted.filter(function (e) { return e.ev === 'master-fadeout-warning'; }).length; };

HX.mountArrange();
/* Locate lanesWrap inside mounted DOM: root.kids[1] is arr-body -> kids[0] is arr-grid -> kids[0] is arr-lanes */
var bodyEl = viewEl.kids[1];
var gridEl = bodyEl.kids[0];
var lanesWrap = gridEl.kids[0];
var pd = lanesWrap._listeners.pointerdown[0];
/* Track 1 starts at y=0, height=60. Clip c1 is at start=0, len=16 -> x=0..160 at zoom=10. Title bar is y=1..13 */
HX.S.ui.snap = false;
pd({ button: 0, clientX: 40, clientY: 6, pointerId: 1 });
lanesWrap._listeners.pointermove.slice(-1)[0]({ clientX: 840, clientY: 6, pointerId: 1 }); /* delta = +800px = +80 beats */
lanesWrap._listeners.pointerup.slice(-1)[0]({ clientX: 840, clientY: 6, pointerId: 1 });
var afterDragMove = warnCount();
var movedStart = tr1.clips[0].start;

/* Put c1 back before fade-out (start=48, len=16, ending at 64) and drag trimR edge (x=638) past bar 17 to beat 72 (x=720) */
tr1.clips[0].start = 48; tr1.clips[0].len = 16; tr1.clips[0].real = true;
pd({ button: 0, clientX: 638, clientY: 30, pointerId: 2 });
lanesWrap._listeners.pointermove.slice(-1)[0]({ clientX: 720, clientY: 30, pointerId: 2 });
lanesWrap._listeners.pointerup.slice(-1)[0]({ clientX: 720, clientY: 30, pointerId: 2 });
var afterTrimR = warnCount();
var trimmedEnd = tr1.clips[0].start + tr1.clips[0].len;

print(JSON.stringify({
  movedStart: movedStart,
  afterDragMove: afterDragMove,
  trimmedEnd: trimmedEnd,
  afterTrimR: afterTrimR
}));
""", scripts=("timemap.js", "tempogrid.js", "regions.js", "arrange.js", "automation.js"))
        self.assertGreaterEqual(r["movedStart"], 75)
        self.assertEqual(r["afterDragMove"], 1)
        self.assertEqual(r["trimmedEnd"], 72)
        self.assertEqual(r["afterTrimR"], 2)


if __name__ == "__main__":
    unittest.main()
