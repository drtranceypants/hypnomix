"""Unit tests for Ableton Live 12 Arrangement Automation Mode (js/automation.js & js/auto_shapes_lfo.js).

Covers:
1. Default S-curve for volume/gain automation + selectable Linear/Step styles + full range (no 3 dB cap).
2. Per-segment Alt/Option-drag curve bending (tension -1..+1), live tension formatting, and Alt+double-click reset.
3. Breakpoint double-click delete & Time-Range Segment Drag with automatic boundary breakpoints.
4. Ramer-Douglas-Peucker envelope simplification (simplifyPoints & simplifyLane).
5. Right-click context menu items, Edit Value parsing/commit, Copy/Paste/Duplicate/Clear, and all 10 Ableton shapes.
6. Auto-focus last touched parameter (mixer, send, device knob) + automated indicator dots (●).
7. Overridden automation detection, #btnReenableAuto lighting up, and HX.auto.reenableAll().
8. Automation Arm live recording (recordPoint / flushRecorded + transport stop auto-simplify).
9. Lock Envelopes (setLocked / isLocked / onClipMoved).
10. Multiple sub-lanes (+ / -) and showAutomatedOnly().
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
var handlers = {}, emitted = [], located = [], commits = [], toasts = [], mcpCalls = [], ctxMenus = [];
var btnState = {};
function makeBtn(id) {
  var classes = {};
  var attrs = {};
  var btn = {
    id: id,
    style: {},
    classList: {
      toggle: function (cls, on) { classes[cls] = !!on; },
      contains: function (cls) { return !!classes[cls]; }
    },
    setAttribute: function (k, v) { attrs[k] = String(v); },
    getAttribute: function (k) { return attrs[k]; },
    toggleAttribute: function () {},
    _classes: classes,
    _attrs: attrs
  };
  btnState[id] = btn;
  return btn;
}
makeBtn('#btnReenableAuto');
makeBtn('#btnAutoMode');
makeBtn('#autoModeBtn');
makeBtn('#btnLockEnv');

var tr = {
  id: 't1', name: 'Lead Vocal', kind: 'audio', role: 'vocal', real: true, color: '#c84',
  faderDb: 0, pan: 0, mute: false, clips: [],
  sends: [{ id: 'rev', name: 'Reverb', db: -12 }],
  devices: [{ id: 'd0', name: 'Filter', real: false, params: [
    { n: 'Cutoff', v: 0.5, min: 0, max: 1, unit: '' },
    { n: 'Resonance', v: 0.25, min: 0, max: 1, unit: '' }
  ] }]
};
var tr2 = {
  id: 't2', name: 'Bass', kind: 'audio', role: 'bass', real: true, color: '#4af',
  faderDb: -3, pan: 0, mute: false, clips: [], sends: [], devices: []
};
var tracks = [tr, tr2];

function applyCommit(op) {
  var h = HX.opHandlers && HX.opHandlers[op.param];
  if (h && h.apply) h.apply(op, op.after);
}

var HX = window.HX = {
  S: { session: { name: 'AbletonTest', tempo: 120, sampleRate: 48000, loop: { start: 4, end: 12 }, tracks: tracks, returns: [], master: null }, ui: { zoom: 20, scrollX: 0, autoArm: false } },
  T: { playing: false, recording: false },
  $: function (sel) { return btnState[sel] || null; },
  h: function (sel, attrs) {
    var el = { tag: sel, attrs: attrs || {}, kids: [], classList: { toggle: function () {}, add: function () {} }, setAttribute: function () {}, append: function () {} };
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
  log: function () {},
  mcp: {
    connected: false,
    tools: ['automation_list', 'automation_get', 'automation_write', 'automation_clear', 'automation_set_state', 'tempo_get_map'],
    has: function () { return true; },
    call: function (tool, args) { mcpCalls.push({ tool: tool, args: args }); return Promise.resolve({ ok: true }); }
  },
  arrange: { dirty: false },
  track: function (id) { return tracks.find(function (x) { return x.id === id; }) || null; },
  allTracks: function () { return tracks.slice(); },
  select: function () {},
  locate: function (b) { located.push(b); },
  pos: function () { return 8; },
  toast: function (m) { toasts.push(m); },
  modalOpen: function () { return false; },
  renderArrangeHeaders: function () {},
  setAuto: function (tid, map) {
    var t = HX.track(tid);
    if (!t) return;
    t.auto = Object.assign({}, t.auto || {}, map);
  },
  openContextMenu: function (x, y, items, label) { ctxMenus.push({ x: x, y: y, items: items, label: label }); return { x: x, y: y, items: items }; },
  clamp: function (v, a, b) { return v < a ? a : v > b ? b : v; },
  dbToGain: function (db) { return db <= -192 ? 0 : Math.pow(10, db / 20); },
  secToBeats: function (s) { return s * 2; },
  beatsToSec: function (b) { return b / 2; },
  fmtDb: function (d) { return (Math.round(d * 10) / 10).toFixed(1); },
  fmtPan: function (p) { return p === 0 ? 'C' : (p < 0 ? 'L' + Math.round(-p * 100) : 'R' + Math.round(p * 100)); },
  commit: function (label, ops) {
    var op = ops[0];
    commits.push({ label: label, op: op });
    applyCommit(op);
    return Promise.resolve();
  }
};
HX.dbToPos = function (db) { var g = HX.dbToGain(db); return g === 0 ? 0 : Math.pow((6 * Math.log2(g) + 192) / 198, 8); };
HX.posToDb = function (pos) { if (pos <= 0) return -193; var g = Math.pow(2, (Math.pow(pos, 1 / 8) * 198 - 192) / 6); return 20 * Math.log10(g); };
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = (
        STANDINS
        + (DAW / "js" / "auto_shapes_lfo.js").read_text(encoding="utf-8") + "\n"
        + (DAW / "js" / "automation.js").read_text(encoding="utf-8") + "\n"
        + body
    )
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


SETUP = r"""
var A = HX.auto;
HX.emit('session');
A.setMode(true);
var d = A.data.t1;
"""


class CurveAndFullRange(unittest.TestCase):
    def test_default_scurve_and_full_range_no_3db_cap(self):
        r = run_js(self, SETUP + r"""
d.lanes.gain = { points: [{ t: 2, v: 0 }, { t: 6, v: 0 }, { t: 10, v: 0 }], state: 'play', curveStyle: 'scurve' };
var deep = A.propose(tr, 'gain', 1, 6, -24);
var edgeDrop = A.propose(tr, 'gain', 0, 2, -48);
var boost = A.propose(tr, 'gain', 1, 6, 6);
A.write(tr, 'gain', deep.call, 'Drop -24 dB');
var afterPts = d.lanes.gain.points;
var midVal = A.evalSegment({ t: 2, v: 0 }, { t: 6, v: -24 }, 4, 'scurve', 0);
var quarterVal = A.evalSegment({ t: 2, v: 0 }, { t: 6, v: -24 }, 3, 'scurve', 0);
var linearQuarter = A.evalSegment({ t: 2, v: 0 }, { t: 6, v: -24 }, 3, 'linear', 0);
console.log(JSON.stringify({
  defaultStyle: A.data.t2.lanes.gain.curveStyle,
  panStyle: A.data.t2.lanes.pan_azimuth.curveStyle,
  muteStyle: A.data.t2.lanes.mute.curveStyle,
  deepV: deep.v,
  deepHeld: deep.held,
  deepCurve: deep.call && deep.call.args.curve,
  edgeDropV: edgeDrop.v,
  boostV: boost.v,
  commits: commits.length,
  minWritten: Math.min.apply(null, afterPts.map(function (p) { return p.v; })),
  midVal: midVal,
  quarterVal: quarterVal,
  linearQuarter: linearQuarter
}));
""")
        self.assertEqual(r["defaultStyle"], "scurve")
        self.assertEqual(r["panStyle"], "linear")
        self.assertEqual(r["muteStyle"], "step")
        self.assertAlmostEqual(r["deepV"], -24.0, places=3)
        self.assertEqual(r["deepHeld"], "")
        self.assertEqual(r["deepCurve"], "s_curve")
        self.assertAlmostEqual(r["edgeDropV"], -48.0, places=3)
        self.assertAlmostEqual(r["boostV"], 6.0, places=3)
        self.assertEqual(r["commits"], 1)
        self.assertAlmostEqual(r["minWritten"], -24.0, places=3)
        # S-curve eases smoothly: at u=0.25, 0.5*(1 - cos(pi/4)) ~= 0.1464 -> ~ -3.51 dB vs linear -6 dB
        self.assertAlmostEqual(r["midVal"], -12.0, places=4)
        self.assertGreater(r["quarterVal"], r["linearQuarter"])

    def test_alt_drag_curve_tension_and_double_click_reset(self):
        r = run_js(self, SETUP + r"""
var a = { t: 0, v: 0 }, b = { t: 4, v: 10 };
var midLin = A.evalSegment(a, b, 2, 'linear', 0);
var midConvex = A.evalSegment(a, b, 2, 'linear', 0.7);
var midConcave = A.evalSegment(a, b, 2, 'linear', -0.7);
var midStep = A.evalSegment(a, b, 2, 'step', 0);
var lblConvex = A.formatTension(0.7, 'scurve');
var lblConcave = A.formatTension(-0.4, 'scurve');
var lblDefault = A.formatTension(0, 'scurve');

d.lanes.gain = { points: [{ t: 2, v: 0, anchor: true }, { t: 6, v: -12, anchor: true }], state: 'play', curveStyle: 'scurve' };
A.setSegmentTension(tr, 'gain', 0, 0.65);
var bentTension = d.lanes.gain.points[0].tension;
var bentMid = A.evalLane(d.lanes.gain, 4, d.controls[0], 'gain');

// Alt + double-click on segment resets tension back to 0
A.dblclick({ row: { autoLane: true, t: tr, control: 'gain' }, beat: 8 }, { altKey: true });
var resetTension = d.lanes.gain.points[0].tension;
var resetMid = A.evalLane(d.lanes.gain, 4, d.controls[0], 'gain');

console.log(JSON.stringify({
  midLin: midLin, midConvex: midConvex, midConcave: midConcave, midStep: midStep,
  lblConvex: lblConvex, lblConcave: lblConcave, lblDefault: lblDefault,
  bentTension: bentTension, bentMid: bentMid,
  resetTension: resetTension, resetMid: resetMid
}));
""")
        self.assertAlmostEqual(r["midLin"], 5.0, places=4)
        self.assertGreater(r["midConvex"], 7.5)
        self.assertLess(r["midConcave"], 2.5)
        self.assertAlmostEqual(r["midStep"], 0.0, places=4)
        self.assertIn("+0.70", r["lblConvex"])
        self.assertIn("Convex", r["lblConvex"])
        self.assertIn("-0.40", r["lblConcave"])
        self.assertIn("Concave", r["lblConcave"])
        self.assertIn("S-Curve", r["lblDefault"])
        self.assertAlmostEqual(r["bentTension"], 0.65, places=2)
        self.assertLess(r["bentMid"], -7.0)  # bowed further along 0 -> -12
        self.assertAlmostEqual(r["resetTension"], 0.0, places=2)
        self.assertAlmostEqual(r["resetMid"], -6.0, places=1)


class SegmentDragAndSimplify(unittest.TestCase):
    def test_time_range_segment_drag_creates_clean_boundary_breakpoints(self):
        r = run_js(self, SETUP + r"""
d.lanes.gain = { points: [{ t: 0, v: 0 }, { t: 5, v: -2 }, { t: 12, v: 0 }], state: 'play', curveStyle: 'scurve' };
A.dragTimeRange(tr, 'gain', 4, 8, -12);
var pts = d.lanes.gain.points;
var atStart = pts.find(function (p) { return Math.abs(p.t - 4) < 0.0005; });
var atPre = pts.find(function (p) { return p.t < 4 && p.t > 3.99; });
var atMid = pts.find(function (p) { return Math.abs(p.t - 5) < 0.0005; });
var atEnd = pts.find(function (p) { return Math.abs(p.t - 8) < 0.0005; });
var atPost = pts.find(function (p) { return p.t > 8 && p.t < 8.01; });
console.log(JSON.stringify({
  commits: commits.length,
  atPre: atPre, atStart: atStart, atMid: atMid, atEnd: atEnd, atPost: atPost
}));
""")
        self.assertEqual(r["commits"], 1)
        self.assertIsNotNone(r["atPre"])
        self.assertIsNotNone(r["atStart"])
        self.assertIsNotNone(r["atMid"])
        self.assertIsNotNone(r["atEnd"])
        self.assertIsNotNone(r["atPost"])
        # Boundary points hold the original value just outside [4, 8], and shift by -12 dB inside!
        self.assertAlmostEqual(r["atStart"]["v"] - r["atPre"]["v"], -12.0, places=1)
        self.assertAlmostEqual(r["atMid"]["v"], -14.0, places=1)
        self.assertAlmostEqual(r["atEnd"]["v"] - r["atPost"]["v"], -12.0, places=1)

    def test_double_click_existing_breakpoint_deletes_it(self):
        r = run_js(self, SETUP + r"""
d.lanes.gain = { points: [{ t: 2, v: 0 }, { t: 6, v: -10 }, { t: 10, v: 0 }], state: 'play', curveStyle: 'linear' };
A.dblclick({ row: { autoLane: true, t: tr, control: 'gain' }, beat: 12 }); // beat 12 = 6 s
var remaining = d.lanes.gain.points.map(function (p) { return [p.t, p.v]; });
console.log(JSON.stringify({ commits: commits.length, remaining: remaining }));
""")
        self.assertEqual(r["commits"], 1)
        self.assertEqual(r["remaining"], [[2, 0], [10, 0]])

    def test_ramer_douglas_peucker_simplification(self):
        r = run_js(self, SETUP + r"""
var dense = [];
for (var i = 0; i <= 50; i++) {
  var t = i * 0.2;
  var v = i <= 25 ? (-12 * (i / 25)) : (-12 + 12 * ((i - 25) / 25));
  // tiny jitter below tolerance
  v += (i > 0 && i < 50 && i !== 25) ? ((i % 2 === 0 ? 1 : -1) * 0.04) : 0;
  dense.push({ t: t, v: v });
}
d.lanes.gain = { points: dense, state: 'play', curveStyle: 'linear' };
var rawCount = d.lanes.gain.points.length;
A.simplifyLane(tr, 'gain', 0.02);
var afterPts = d.lanes.gain.points;
console.log(JSON.stringify({
  rawCount: rawCount,
  afterCount: afterPts.length,
  first: afterPts[0],
  last: afterPts[afterPts.length - 1],
  minV: Math.min.apply(null, afterPts.map(function (p) { return p.v; })),
  toast: toasts[toasts.length - 1]
}));
""")
        self.assertEqual(r["rawCount"], 51)
        self.assertLessEqual(r["afterCount"], 5)
        self.assertAlmostEqual(r["first"]["t"], 0.0, places=3)
        self.assertAlmostEqual(r["last"]["t"], 10.0, places=3)
        self.assertAlmostEqual(r["minV"], -12.0, places=1)
        self.assertIn("Simplified", r["toast"])


class ContextMenuShapesAndClipboard(unittest.TestCase):
    def test_context_menu_edit_value_copy_paste_duplicate_clear_and_all_10_shapes(self):
        r = run_js(self, SETUP + r"""
d.lanes.gain = { points: [{ t: 2, v: 0, anchor: true }, { t: 6, v: -6, anchor: true }], state: 'play', curveStyle: 'scurve' };
var items = A.buildContextMenuItems({ track: tr, control: 'gain', sec: 4, pointIdx: 1 });
var labels = items.filter(function (x) { return x.label; }).map(function (x) { return x.label; });

// Value parsing
var parsedDb = A.parseValue(d.controls[0], '-6.0 dB');
var parsedInf = A.parseValue(d.controls[0], '-inf');
var parsedPct = A.parseValue({ control: 'plugin:0:0', min: 0, max: 1 }, '45%');
var parsedPan = A.parseValue({ control: 'pan_azimuth', min: -1, max: 1 }, 'L50');

// Edit point value directly
A.editPointValue(tr, 'gain', 1, '-18.5 dB');
var editedMin = Math.min.apply(null, d.lanes.gain.points.map(function (p) { return p.v; }));

// Copy, Paste, Duplicate, Clear
A.copyRange(tr, 'gain', 2, 6);
A.pasteRange(tr, 'gain', 10);
var hasPasted = d.lanes.gain.points.some(function (p) { return p.t >= 10 && Math.abs(p.v - (-18.5)) < 0.2; });
A.duplicateRange(tr, 'gain', 2, 6);
var hasDup = d.lanes.gain.points.some(function (p) { return p.t >= 6.1 && p.t <= 10.1 && Math.abs(p.v - (-18.5)) < 0.2; });
A.clearLane(tr, 'gain');
var clearedCount = d.lanes.gain.points.length;

// All 10 Ableton shapes via HX.autoShapes
var shapes10 = HX.autoShapes.MENU_SHAPES;
var shapeResults = {};
shapes10.forEach(function (sid) {
  var pts = HX.autoShapes.generate(sid, 4, 8, -12, 0, 1);
  shapeResults[sid] = { count: pts.length, first: pts[0], last: pts[pts.length - 1] };
});

// Inserting shape respects A.rangeSel
A.rangeSel = { trackId: 't1', control: 'gain', startSec: 2, endSec: 6 };
HX.autoShapes.insertIntoLane(tr, 'gain', 'duck_pump');
var duckPts = d.lanes.gain.points;

console.log(JSON.stringify({
  labels: labels,
  parsedDb: parsedDb, parsedInf: parsedInf, parsedPct: parsedPct, parsedPan: parsedPan,
  editedMin: editedMin, hasPasted: hasPasted, hasDup: hasDup, clearedCount: clearedCount,
  shapes10: shapes10, shapeResults: shapeResults,
  duckCount: duckPts.length, duckFirstT: duckPts[0] && duckPts[0].t, duckLastT: duckPts[duckPts.length - 1] && duckPts[duckPts.length - 1].t
}));
""")
        for expected in (
            "Edit Value…", "Insert Shape ▸", "S-Curve (Smooth)", "Linear", "Step / Hold",
            "Simplify Envelope", "Duplicate Selection", "Copy Automation", "Paste Automation",
            "Clear Envelope", "Lock Envelopes", "Show Automated Parameters",
        ):
            self.assertIn(expected, r["labels"])
        self.assertAlmostEqual(r["parsedDb"], -6.0, places=2)
        self.assertAlmostEqual(r["parsedInf"], -60.0, places=2)
        self.assertAlmostEqual(r["parsedPct"], 0.45, places=3)
        self.assertAlmostEqual(r["parsedPan"], -0.5, places=2)
        self.assertAlmostEqual(r["editedMin"], -18.5, places=1)
        self.assertTrue(r["hasPasted"])
        self.assertTrue(r["hasDup"])
        self.assertEqual(r["clearedCount"], 0)
        self.assertEqual(len(r["shapes10"]), 10)
        for sid in r["shapes10"]:
            self.assertGreaterEqual(r["shapeResults"][sid]["count"], 2, sid)
        # S-Curve Rise goes low -> high; S-Curve Fall goes high -> low
        self.assertAlmostEqual(r["shapeResults"]["s_curve_rise"]["first"]["value"], -12.0, places=2)
        self.assertAlmostEqual(r["shapeResults"]["s_curve_rise"]["last"]["value"], 0.0, places=2)
        self.assertAlmostEqual(r["shapeResults"]["s_curve_fall"]["first"]["value"], 0.0, places=2)
        self.assertAlmostEqual(r["shapeResults"]["s_curve_fall"]["last"]["value"], -12.0, places=2)
        # Duck pump inserted over rangeSel [2s, 6s]
        self.assertGreater(r["duckCount"], 8)
        self.assertAlmostEqual(r["duckFirstT"], 2.0, places=2)
        self.assertAlmostEqual(r["duckLastT"], 6.0, places=2)


class AutoFocusOverrideArmLockAndSubLanes(unittest.TestCase):
    def test_auto_focus_last_touched_param_and_automated_dot(self):
        r = run_js(self, SETUP + r"""
d.lanes.gain.points = [{ t: 1, v: -3 }, { t: 4, v: 0 }];
var hasGain = A.hasAutomation('t1', 'gain');
var hasPan = A.hasAutomation('t1', 'pan_azimuth');
// Touch Pan
HX.emit('param', { trackId: 't1', param: 'pan', after: 0.35 });
var afterPan = tr.autoShown.slice();
// Touch Send
HX.emit('param', { trackId: 't1', param: 'send', key: 'rev', after: -6 });
var afterSend = tr.autoShown.slice();
// Touch Device knob
HX.emit('param', { trackId: 't1', param: 'device', devIdx: 0, paramIdx: 1, after: 0.8 });
var afterDev = tr.autoShown.slice();
// Switch back to gain and inspect header for ● dot
A.focusParam('t1', 'gain');
var hdrs = A.headers(tr);
function textOf(node) {
  if (typeof node === 'string') return node;
  if (!node || !node.kids) return '';
  return node.kids.map(textOf).join('');
}
var hdrText = textOf(hdrs[0]);
console.log(JSON.stringify({
  hasGain: hasGain, hasPan: hasPan,
  afterPan: afterPan, afterSend: afterSend, afterDev: afterDev,
  hdrText: hdrText
}));
""")
        self.assertTrue(r["hasGain"])
        self.assertFalse(r["hasPan"])
        self.assertEqual(r["afterPan"][0], "pan_azimuth")
        self.assertEqual(r["afterSend"][0], "send:rev")
        self.assertEqual(r["afterDev"][0], "plugin:0:1")
        self.assertIn("● Fader", r["hdrText"])

    def test_overridden_automation_and_reenable_all(self):
        r = run_js(self, SETUP + r"""
HX.mcp.connected = true;
d.lanes.gain = { points: [{ t: 1, v: 0 }, { t: 4, v: -6 }], state: 'play', curveStyle: 'scurve', overridden: false };
// User moves fader manually while Automation Arm is OFF
HX.S.ui.autoArm = false;
HX.emit('param', { trackId: 't1', param: 'fader', after: -2 });
var overriddenBefore = A.isOverridden('t1', 'gain');
var btnOnBefore = btnState['#btnReenableAuto']._classes.on;
var ariaBefore = btnState['#btnReenableAuto']._attrs['aria-pressed'];
A.reenableAll().then(function (res) {
  console.log(JSON.stringify({
    overriddenBefore: overriddenBefore,
    btnOnBefore: btnOnBefore,
    ariaBefore: ariaBefore,
    overriddenAfter: A.isOverridden('t1', 'gain'),
    stateAfter: d.lanes.gain.state,
    btnOnAfter: btnState['#btnReenableAuto']._classes.on,
    reenabledCount: res.count,
    mcpCalls: mcpCalls,
    toast: toasts[toasts.length - 1]
  }));
});
""")
        self.assertTrue(r["overriddenBefore"])
        self.assertTrue(r["btnOnBefore"])
        self.assertEqual(r["ariaBefore"], "true")
        self.assertFalse(r["overriddenAfter"])
        self.assertEqual(r["stateAfter"], "play")
        self.assertFalse(r["btnOnAfter"])
        self.assertEqual(r["reenabledCount"], 1)
        self.assertEqual(r["mcpCalls"][0]["tool"], "automation_set_state")
        self.assertEqual(r["mcpCalls"][0]["args"]["state"], "play")
        self.assertIn("Re-enabled 1", r["toast"])

    def test_automation_arm_live_recording_and_auto_simplify_on_stop(self):
        r = run_js(self, SETUP + r"""
d.lanes.gain = { points: [], state: 'manual', curveStyle: 'scurve', overridden: false };
HX.S.ui.autoArm = true;
HX.T.playing = true;
HX.emit('transport'); // starts rolling
// Record a dense 30-point ramp while playing
for (var i = 0; i < 30; i++) {
  A.recordPoint('t1', 'fader', -18 + (18 * i / 29), 4 + i * 0.25);
}
var liveCount = d.lanes.gain.points.length;
// Stop transport -> auto-flushes and RDP-simplifies!
HX.T.playing = false;
HX.emit('transport');
var flushedCount = d.lanes.gain.points.length;
var recordedBadge = d.lanes.gain.recorded;
console.log(JSON.stringify({
  isArmed: A.isArmed(),
  liveCount: liveCount,
  flushedCount: flushedCount,
  recordedBadge: recordedBadge,
  commits: commits.length,
  state: d.lanes.gain.state
}));
""")
        self.assertTrue(r["isArmed"])
        self.assertEqual(r["liveCount"], 30)
        self.assertLess(r["recordedBadge"], 10)  # RDP-thinned from 30 collinear points down to ~2 keyframes!
        self.assertEqual(r["commits"], 1)
        self.assertEqual(r["state"], "play")

    def test_lock_envelopes_and_clip_move_behavior(self):
        r = run_js(self, SETUP + r"""
d.lanes.gain = { points: [{ t: 2, v: -6 }, { t: 4, v: -12 }], state: 'play', curveStyle: 'linear' };
A.setLocked(true);
var lockedState = A.isLocked();
var lockedUi = HX.S.ui.lockEnvelopes;
var blocked = A.onClipMoved('t1', 4, 12, 4); // beat 4..8 = 2s..4s -> move to beat 12 (6s)
var ptsLocked = d.lanes.gain.points.map(function (p) { return p.t; });

A.setLocked(false);
var unlockedState = A.isLocked();
var moved = A.onClipMoved('t1', 4, 12, 4);
var ptsMoved = d.lanes.gain.points.map(function (p) { return p.t; });
console.log(JSON.stringify({
  lockedState: lockedState, lockedUi: lockedUi, blocked: blocked, ptsLocked: ptsLocked,
  unlockedState: unlockedState, moved: moved, ptsMoved: ptsMoved
}));
""")
        self.assertTrue(r["lockedState"])
        self.assertTrue(r["lockedUi"])
        self.assertTrue(r["blocked"]["locked"])
        self.assertFalse(r["blocked"]["moved"])
        self.assertEqual(r["ptsLocked"], [2, 4])
        self.assertFalse(r["unlockedState"])
        self.assertTrue(r["moved"]["moved"])
        self.assertEqual(r["ptsMoved"], [6, 8])

    def test_multiple_sub_lanes_and_show_automated_only(self):
        r = run_js(self, SETUP + r"""
d.lanes.gain.points = [{ t: 1, v: -4 }];
d.lanes.pan_azimuth.points = [{ t: 2, v: 0.5 }];
d.lanes.trim.points = [];
var added1 = A.addSubLane('t1'); // prefers automated unshown param (pan_azimuth)
var added2 = A.addSubLane('t1', 'trim');
var rows3 = A.rows(tr, 0).map(function (row) { return row.control; });
var autoOnly = A.showAutomatedOnly('t1');
var rowsAuto = A.rows(tr, 0).map(function (row) { return row.control; });
A.removeSubLane('t1', 'pan_azimuth');
var rowsAfterRm = A.rows(tr, 0).map(function (row) { return row.control; });
console.log(JSON.stringify({
  added1: added1, added2: added2,
  rows3: rows3, autoOnly: autoOnly, rowsAuto: rowsAuto, rowsAfterRm: rowsAfterRm
}));
""")
        self.assertEqual(r["added1"], "pan_azimuth")
        self.assertEqual(r["added2"], "trim")
        self.assertEqual(r["rows3"], ["gain", "pan_azimuth", "trim"])
        self.assertEqual(r["autoOnly"], ["gain", "pan_azimuth"])
        self.assertEqual(r["rowsAuto"], ["gain", "pan_azimuth"])
        self.assertEqual(r["rowsAfterRm"], ["gain"])


if __name__ == "__main__":
    unittest.main()
