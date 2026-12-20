"""The DAW view's warp marker handles (js/warp.js) and mock engine warp tools (js/mock.js):
wired into the page, Clip detail view, and Arrangement; every gesture commits one engine call
(one undo step); snapping is off by default and only active with Shift; dragging shows ms delta;
crossing neighbours or leaving the clip is refused."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var handlers = {}, commits = [], toasts = [], logs = [];
var tr = { id: 't1', name: 'Lead Vocal', kind: 'audio', role: 'vocal', real: true, color: '#c84', faderDb: 0, pan: 0, clips: [] };
var clip1 = { id: 'r1', name: 'Verse 1', start: 4, len: 8, kind: 'audio', real: true, gainDb: 0, fadeIn: 0, fadeOut: 0, peaks: new Float32Array(16) };
tr.clips.push(clip1);
var HX = window.HX = {
  S: { session: { name: 'Demo', tempo: 120, sampleRate: 48000, tracks: [tr], returns: [], master: null }, ui: { zoom: 10, clipId: 'r1', trackId: 't1', bottom: 'clip' } },
  h: function (tag, attrs) {
    var el = {
      tag: tag, attrs: attrs || {}, children: [], style: {}, dataset: {},
      classList: {
        _s: new Set(),
        add: function (c) { this._s.add(c); },
        remove: function (c) { this._s.delete(c); },
        contains: function (c) { return this._s.has(c); },
        toggle: function (c, on) { if (on) this._s.add(c); else this._s.delete(c); },
      },
      _listeners: {},
      addEventListener: function (ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
      setAttribute: function (k, v) { this.attrs[k] = v; },
      append: function () { for (var i = 0; i < arguments.length; i++) if (arguments[i] != null) this.children.push(arguments[i]); },
      replaceChild: function () {},
      querySelector: function () { return null; },
      focus: function () {},
      getBoundingClientRect: function () { return { left: 0, width: 400 }; },
      clientWidth: 400,
      isConnected: true,
    };
    return el;
  },
  on: function (ev, f) { (handlers[ev] = handlers[ev] || []).push(f); },
  emit: function () {},
  log: function (lvl, msg) { logs.push([lvl, msg]); },
  mcp: { connected: false, tools: [], has: function () { return true; }, call: function () { return Promise.resolve({}); } },
  arrange: { dirty: false },
  track: function (id) { return id === 't1' ? tr : null; },
  allTracks: function () { return [tr]; },
  findClip: function (id) { return id === 'r1' ? { track: tr, clip: clip1 } : null; },
  toast: function (m) { toasts.push(m); },
  modalOpen: function () { return false; },
  clamp: function (v, a, b) { return v < a ? a : v > b ? b : v; },
  secToBeats: function (s) { return s * 2; },
  beatsToSec: function (b) { return b / 2; },
  hash: function () { return 1; },
  rng: function () { return function () { return 0.5; }; },
  commit: function (label, ops) {
    commits.push({ label: label, ops: ops });
    ops.forEach(function (op) {
      var h = HX.opHandlers[op.param];
      if (h && h.apply) h.apply(op, op.after);
    });
    return Promise.resolve();
  }
};
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = (
        STANDINS
        + (DAW / "js" / "mock.js").read_text(encoding="utf-8")
        + "\n"
        + (DAW / "js" / "warp.js").read_text(encoding="utf-8")
        + "\n"
        + body
    )
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class Wiring(unittest.TestCase):
    def test_page_loads_warp_and_hooks_clip_and_arrange(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script src="(js/[^"]+)"', html)
        self.assertIn("js/warp.js", scripts)
        self.assertGreater(scripts.index("js/warp.js"), scripts.index("js/regions.js"))
        dev = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        self.assertIn("HX.warp.mountClip", dev)
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("HX.warp.drawArrange", arr)
        js = (DAW / "js" / "warp.js").read_text(encoding="utf-8")
        for needle in ("region_get_warp", "region_set_warp", "region_clear_warp", "'warp region'", "'clear region warp'"):
            self.assertIn(needle, js)
        self.assertIsNone(re.search(r"""['"<]\s*\w*\s+on[a-z]+=["']""", js))
        for line in js.splitlines():
            if "//" in line and "://" not in line:
                self.assertNotRegex(line.split("//", 1)[1], r"(;|\)\s*\{|=>)\s*$", line)
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        for sel in (".warp-stage", ".warp-overlay", ".warp-line", ".warp-handle", ".warp-delta", ".warp-clear"):
            self.assertIn(sel, css)


    def test_undo_of_a_warp_edit_redraws_the_clip_view_and_a_refused_one_keeps_the_cache(self):
        dev = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        self.assertIn("(op.param === 'regionWarp' || op.param === 'regionClearWarp') && S.ui.bottom === 'clip' && op.key === S.ui.clipId", dev)
        reg = (DAW / "js" / "regions.js").read_text(encoding="utf-8")
        self.assertIn("if (!bad) for (const o of seq) if (H[o.param].done) await H[o.param].done(", reg)


    def test_the_envelope_area_starts_below_the_warp_strip_in_drawing_and_hit_testing(self):
        env = (DAW / "js" / "envelope.js").read_text(encoding="utf-8")
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        strip = int(re.search(r"^\.warp-overlay \{[^}]*\bheight: (\d+)px", css, re.M).group(1))
        top = int(re.search(r"const PAD_TOP = (\d+), PAD_BOT = \d+;", env).group(1))
        self.assertGreater(top, strip)                                            # the highest point (+6 dB) is clear of the strip
        a, b = env.index("function dbToY"), env.index("function tToX")
        self.assertNotIn("pad = 8", env[a:b])
        self.assertEqual(env[a:b].count("PAD_TOP"), 4)                            # both the drawing's and the clicks' mapping use it


class WarpLogic(unittest.TestCase):
    def test_mock_engine_warp_tools_roundtrip(self):
        r = run_js(self, r"""
HX.mockWarp.reset();
var empty = HX.mockWarp.region_get_warp({ region_id: 'r1' });
var setRes = HX.mockWarp.region_set_warp({ region_id: 'r1', anchors: [
  { source_time: 3.0, timeline_time: 3.05 },
  { source_time: 4.5, timeline_time: 4.4 }
] });
var got = HX.mockWarp.region_get_warp({ region_id: 'r1' });
var cleared = HX.mockWarp.region_clear_warp({ region_id: 'r1' });
var after = HX.mockWarp.region_get_warp({ region_id: 'r1' });
console.log(JSON.stringify({ empty: empty, setRes: setRes, got: got, cleared: cleared, after: after }));
""")
        self.assertFalse(r["empty"]["warped"])
        self.assertEqual(r["empty"]["anchors"], [])
        self.assertTrue(r["setRes"]["warped"])
        self.assertEqual(len(r["got"]["anchors"]), 2)
        self.assertAlmostEqual(r["got"]["anchors"][0]["timeline_time"], 3.05)
        self.assertFalse(r["cleared"]["warped"])
        self.assertEqual(r["after"]["anchors"], [])

    def test_drag_move_delta_ms_and_modifier_snap(self):
        # clip1: start=4 beats (2.0s), len=8 beats (4.0s) -> [2.0s, 6.0s]
        r = run_js(self, r"""
var anchors = [
  { source_time: 2.5, timeline_time: 2.5 },
  { source_time: 4.0, timeline_time: 4.0 },
  { source_time: 5.5, timeline_time: 5.5 }
];
var freeMove = HX.warp.proposeMove(clip1, anchors, 1, 4.037, { snap: false });
var snapMove = HX.warp.proposeMove(clip1, anchors, 1, 4.037, { snap: true });
console.log(JSON.stringify({ freeMove: freeMove, snapMove: snapMove }));
""")
        self.assertTrue(r["freeMove"]["ok"])
        self.assertAlmostEqual(r["freeMove"]["timeline_time"], 4.037, places=6)
        self.assertEqual(r["freeMove"]["deltaMs"], 37)
        # At 120 BPM, 1/4 beat (sixteenth) = 0.125 s; 4.037 s snaps to 4.0 s
        self.assertTrue(r["snapMove"]["ok"])
        self.assertAlmostEqual(r["snapMove"]["timeline_time"], 4.0, places=6)
        self.assertEqual(r["snapMove"]["deltaMs"], 0)

    def test_refusals_crossing_and_outside_clip(self):
        r = run_js(self, r"""
var anchors = [
  { source_time: 2.5, timeline_time: 2.5 },
  { source_time: 4.0, timeline_time: 4.0 },
  { source_time: 5.5, timeline_time: 5.5 }
];
var crossLeft = HX.warp.proposeMove(clip1, anchors, 1, 2.4, { snap: false });
var crossRight = HX.warp.proposeMove(clip1, anchors, 1, 5.6, { snap: false });
var outLeft = HX.warp.proposeMove(clip1, anchors, 0, 1.9, { snap: false });
var outRight = HX.warp.proposeMove(clip1, anchors, 2, 6.1, { snap: false });
var addOut = HX.warp.proposeAdd(clip1, anchors, 1.5);
var addCollide = HX.warp.proposeAdd(clip1, anchors, 4.001);
console.log(JSON.stringify({
  crossLeft: crossLeft, crossRight: crossRight,
  outLeft: outLeft, outRight: outRight,
  addOut: addOut, addCollide: addCollide
}));
""")
        for k in ("crossLeft", "crossRight", "addCollide"):
            self.assertFalse(r[k]["ok"])
            self.assertIn("cross", r[k]["reason"])
        for k in ("outLeft", "outRight", "addOut"):
            self.assertFalse(r[k]["ok"])
            self.assertIn("outside", r[k]["reason"])

    def test_add_delete_clear_and_single_commit_calls(self):
        r = run_js(self, r"""
HX.mockWarp.reset();
HX.mockWarp.region_set_warp({ region_id: 'r1', anchors: [
  { source_time: 3.0, timeline_time: 3.0 },
  { source_time: 5.0, timeline_time: 5.0 }
] });
HX.warp.setCached('r1', HX.mockWarp.region_get_warp({ region_id: 'r1' }).anchors);

var added = HX.warp.proposeAdd(clip1, HX.warp.getCached('r1').anchors, 4.0);
HX.warp.commitSet(tr, clip1, added.anchors, 'Add warp');
var afterAdd = HX.mockWarp.region_get_warp({ region_id: 'r1' }).anchors;

var deleted = HX.warp.proposeDelete(clip1, afterAdd, 1);
HX.warp.commitSet(tr, clip1, deleted.anchors, 'Delete warp');
var afterDel = HX.mockWarp.region_get_warp({ region_id: 'r1' }).anchors;

HX.warp.commitClear(tr, clip1);
var afterClear = HX.mockWarp.region_get_warp({ region_id: 'r1' }).anchors;

var calls = commits.map(function (c) {
  var op = c.ops[0];
  return { count: c.ops.length, call: HX.opHandlers[op.param].call(op, op.after) };
});
console.log(JSON.stringify({ afterAdd: afterAdd, afterDel: afterDel, afterClear: afterClear, calls: calls }));
""")
        self.assertEqual(len(r["afterAdd"]), 3)
        self.assertAlmostEqual(r["afterAdd"][1]["source_time"], 4.0)
        self.assertEqual(len(r["afterDel"]), 2)
        self.assertEqual(len(r["afterClear"]), 0)
        self.assertEqual(len(r["calls"]), 3)
        self.assertEqual(r["calls"][0]["call"]["tool"], "region_set_warp")
        self.assertEqual(r["calls"][1]["call"]["tool"], "region_set_warp")
        self.assertEqual(r["calls"][2]["call"]["tool"], "region_clear_warp")
        for c in r["calls"]:
            self.assertEqual(c["count"], 1)

    def test_added_anchor_keeps_the_source_offset_it_plays_at(self):
        # clip1 is [2.0s, 6.0s] on the timeline; source_time is seconds in the original audio, not session time
        r = run_js(self, r"""
var none = HX.warp.interpolateSourceTime(clip1, [], 3.0);
var one = [{ source_time: 1.2, timeline_time: 3.0 }];
var before = HX.warp.interpolateSourceTime(clip1, one, 2.5);
var after = HX.warp.interpolateSourceTime(clip1, one, 5.0);
console.log(JSON.stringify({ none: none, before: before, after: after }));
""")
        self.assertAlmostEqual(r["none"], 1.0)
        self.assertAlmostEqual(r["before"], 0.7)
        self.assertAlmostEqual(r["after"], 3.2)

    def test_arrow_keys_move_a_handle_one_commit_per_press(self):
        r = run_js(self, r"""
HX.mockWarp.reset();
HX.mockWarp.region_set_warp({ region_id: 'r1', anchors: [
  { source_time: 1.0, timeline_time: 3.0 },
  { source_time: 3.0, timeline_time: 5.0 }
] });
var wrap = HX.h('div.clipd'), cv = HX.h('canvas');
var ui = HX.warp.mountClip(wrap, cv, tr, clip1);
setTimeout(function () {
  var hs = ui.overlay.children.filter(function (el) { return el.attrs['data-idx'] === '0'; });
  var k = hs[hs.length - 1]._listeners.keydown[0];
  k({ key: 'ArrowRight', altKey: false, preventDefault: function () {}, stopPropagation: function () {} });
  console.log(JSON.stringify({ n: commits.length, after: commits[0].ops[0].after }));
}, 0);
""")
        self.assertEqual(r["n"], 1)
        self.assertAlmostEqual(r["after"][0]["timeline_time"], 3.01)
        self.assertAlmostEqual(r["after"][0]["source_time"], 1.0)

    def test_a_key_adds_a_marker_at_the_playhead_in_one_commit(self):
        r = run_js(self, r"""
HX.mockWarp.reset();
HX.pos = function () { return 8; };
var ui = HX.warp.mountClip(HX.h('div.clipd'), HX.h('canvas'), tr, clip1);
setTimeout(function () {
  var k = ui.overlay._listeners.keydown[0];
  k({ key: 'a', preventDefault: function () {}, stopPropagation: function () {} });
  setTimeout(function () {
    HX.pos = function () { return 40; };
    k({ key: 'A', preventDefault: function () {}, stopPropagation: function () {} });
    setTimeout(function () {
      console.log(JSON.stringify({ n: commits.length, after: commits[0].ops[0].after, tab: ui.overlay.attrs.tabindex, toasts: toasts }));
    }, 0);
  }, 0);
}, 0);
""")
        self.assertEqual(r["n"], 1)
        self.assertEqual(r["tab"], "0")
        self.assertEqual(len(r["after"]), 1)
        self.assertAlmostEqual(r["after"][0]["timeline_time"], 4.0)
        self.assertAlmostEqual(r["after"][0]["source_time"], 2.0)
        self.assertTrue(any("outside" in t for t in r["toasts"]), r["toasts"])

    def test_draw_arrange_draws_marker_lines(self):
        r = run_js(self, r"""
HX.warp.setCached('r1', [
  { source_time: 3.0, timeline_time: 3.0 },
  { source_time: 5.0, timeline_time: 5.0 }
]);
var lines = [];
var ctx = {
  save: function () {}, restore: function () {},
  beginPath: function () {}, stroke: function () {},
  moveTo: function (x, y) { this._x = x; this._y0 = y; },
  lineTo: function (x, y) { lines.push([this._x, this._y0, x, y]); }
};
HX.warp.drawArrange(ctx, clip1, 100, 10, 400, 40, { '--acc': '#e0a96d' });
console.log(JSON.stringify({ lines: lines }));
""")
        # clip1 is [2.0s, 6.0s], width 400 starting at x=100 -> 3.0s is at 200.5, 5.0s is at 400.5
        self.assertEqual(len(r["lines"]), 2)
        self.assertAlmostEqual(r["lines"][0][0], 200.5)
        self.assertAlmostEqual(r["lines"][1][0], 400.5)


ENGINE = r"""
var window = globalThis;
globalThis.localStorage = { getItem: function () { return null; }, setItem: function () {} };
globalThis.requestAnimationFrame = function (f) { setTimeout(f, 0); };
var subs = {}, toasts = [], calls = [];
function mkEl(tag, attrs) {
  var el = { tag: tag, attrs: attrs || {}, children: [], style: {}, dataset: {}, hidden: false,
    classList: { _s: new Set(), add: function (c) { this._s.add(c); }, remove: function (c) { this._s.delete(c); }, contains: function (c) { return this._s.has(c); }, toggle: function () {} },
    _l: {}, addEventListener: function (ev, fn) { (this._l[ev] = this._l[ev] || []).push(fn); }, removeEventListener: function () {},
    setAttribute: function (k, v) { this.attrs[k] = v; },
    append: function () { for (var i = 0; i < arguments.length; i++) if (arguments[i] != null) this.children.push(arguments[i]); },
    replaceChild: function () {}, querySelector: function () { return null; }, focus: function () {},
    getBoundingClientRect: function () { return { left: 0, width: 400 }; }, clientWidth: 400, isConnected: true };
  if (tag.indexOf('warp-handle') >= 0) el.classList.add('warp-handle');
  Object.defineProperty(el, 'innerHTML', { set: function () { this.children = []; }, get: function () { return ''; } });
  return el;
}
/* simulated engine: one track, regions replaced on every warp (new id), undo/redo by snapshots */
var eng = { regions: [{ regionId: 'r1', name: 'Lead', startSample: 48000 * 2, lengthSamples: 48000 * 4, type: 'audio' }], warp: {}, n: 0, undo: [], redo: [] };
function snapE() { return JSON.stringify({ regions: eng.regions, warp: eng.warp }); }
function restoreE(s) { var o = JSON.parse(s); eng.regions = o.regions; eng.warp = o.warp; }
function replaceRegion(rid, anchors, name) {
  var i = eng.regions.findIndex(function (g) { return g.regionId === rid; });
  if (i < 0) throw new Error('no region ' + rid);
  eng.undo.push({ name: name, s: snapE() }); eng.redo = [];
  var nid = 'r1w' + (++eng.n);
  eng.regions[i] = Object.assign({}, eng.regions[i], { regionId: nid });
  eng.warp[nid] = anchors;
  return { regionId: nid, previousRegionId: rid, warped: anchors.length > 0, anchors: anchors };
}
var HX = window.HX = {
  on: function (ev, fn) { (subs[ev] = subs[ev] || []).push(fn); },
  emit: function (ev, d) { (subs[ev] || []).forEach(function (f) { f(d); }); },
  h: mkEl, toast: function (m) { toasts.push(m); }, arrange: { dirty: false }, PEAK_RES: 16,
  dbToGain: function () { return 1; }, hash: function () { return 1; },
  clamp: function (v, a, b) { return v < a ? a : v > b ? b : v; }, modalOpen: function () { return false; },
  mcp: { connected: true, has: function (t) { return t !== 'take_list' || !globalThis.noTakeList; },
    trackRegions: function () { return Promise.resolve({ regions: JSON.parse(JSON.stringify(eng.regions)) }); },
    call: function (tool, args) {
      calls.push([tool, JSON.parse(JSON.stringify(args))]);
      try {
        if (tool === 'region_get_warp') return Promise.resolve({ regionId: args.region_id, warped: !!(eng.warp[args.region_id] || []).length, anchors: eng.warp[args.region_id] || [] });
        if (tool === 'region_set_warp') return Promise.resolve(replaceRegion(args.region_id, args.anchors, 'warp region'));
        if (tool === 'region_clear_warp') return Promise.resolve(replaceRegion(args.region_id, [], 'clear region warp'));
        if (tool === 'region_get_info') return Promise.resolve({});
        if (tool === 'take_list') return Promise.resolve({ sampleRate: 48000, takes: [], comp: { id: 'p1', regions: eng.regions.map(function (g) {
          return { id: g.regionId, positionSamples: g.startSample, lengthSamples: g.lengthSamples, startSamples: 48000 }; }) } });
        if (tool === 'session_undo' || tool === 'session_redo') {
          var from = tool === 'session_undo' ? eng.undo : eng.redo, to = tool === 'session_undo' ? eng.redo : eng.undo;
          var ub = eng.undo.length, rb = eng.redo.length; var e = from.pop();
          if (e) { to.push({ name: e.name, s: snapE() }); restoreE(e.s); }
          return Promise.resolve({ undoDepthBefore: ub, undoDepthAfter: eng.undo.length, redoDepthBefore: rb, redoDepthAfter: eng.redo.length,
            nextRedo: (eng.redo[eng.redo.length - 1] || {}).name, nextUndo: (eng.undo[eng.undo.length - 1] || {}).name });
        }
        return Promise.reject(new Error('-32601 ' + tool));
      } catch (e) { return Promise.reject(e); }
    } },
};
"""


def run_engine_js(case, body):
    """warp.js on the page's own store.js and regions.js, against a simulated engine that replaces the region with a
    new id on every warp (as the engine README says) and undoes by snapshots"""
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = ENGINE + "".join((DAW / "js" / f).read_text(encoding="utf-8") + "\n" for f in ("store.js", "regions.js", "warp.js")) + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


E2E_SETUP = r"""
var S = HX.S;
S.session = { name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 64, tracks: [{ id: 't1', name: 'Lead', kind: 'audio', real: true, clips: [] }], returns: [], master: null };
S.session.tracks[0].clips = eng.regions.map(function (g) { return HX.regionToClip(g, 48000, 120); });
S.ui.clipId = 'r1'; S.ui.trackId = 't1';
var view = null;
function render() { var f = HX.findClip(S.ui.clipId); if (!f) { view = null; return; } view = HX.warp.mountClip(mkEl('div.clipd'), mkEl('canvas'), f.track, f.clip); }
HX.on('select', render);
function wait(ms) { return new Promise(function (r) { setTimeout(r, ms || 30); }); }
function handles() { return view ? view.overlay.children.filter(function (e) { return e.tag.indexOf('warp-handle') >= 0; }) : []; }
function sets() { return calls.filter(function (c) { return c[0] === 'region_set_warp' || c[0] === 'region_clear_warp'; }).map(function (c) { return c[1]; }); }
function times() { return HX.warp.getCached(S.ui.clipId).anchors.map(function (a) { return a.timeline_time; }); }
"""


class WarpOnTheEngine(unittest.TestCase):
    def test_view_follows_the_new_region_id_and_undo_redo_bring_markers_back(self):
        r = run_engine_js(self, E2E_SETUP + r"""
(async function () {
  var o = {};
  render(); await wait();
  /* the clip is [2 s, 6 s] and starts 1 s into its file (take_list startSamples): a first anchor at 4 s plays 3 s of it */
  await view.overlay._l.dblclick[0]({ clientX: 200, target: view.overlay }); await wait(80);
  o.add = { id: S.ui.clipId, handles: handles().length, sent: sets()[0] };
  handles()[0]._l.keydown[0]({ key: 'ArrowRight', altKey: false, preventDefault: function () {}, stopPropagation: function () {} });
  await wait(80);
  o.move = { id: S.ui.clipId, handles: handles().length, sentTo: sets()[1].region_id, times: times(), hist: S.history.length, toasts: toasts.slice() };
  await HX.undo(); await wait(80); o.undo1 = { id: S.ui.clipId, times: times(), handles: handles().length };
  await HX.undo(); await wait(80); o.undo2 = { id: S.ui.clipId, times: times(), handles: handles().length };
  await HX.redo(); await wait(80); o.redo1 = { id: S.ui.clipId, times: times() };
  await HX.redo(); await wait(80); o.redo2 = { id: S.ui.clipId, times: times(), handles: handles().length, toasts: toasts.slice(-1) };
  view.clearBtn._l.click[0]({}); await wait(80);
  o.clear = { id: S.ui.clipId, handles: handles().length, last: calls.filter(function (c) { return c[0] === 'region_clear_warp'; }).map(function (c) { return c[1].region_id; }) };
  console.log(JSON.stringify(o));
})().catch(function (e) { console.log(JSON.stringify({ err: String(e && e.stack) })); });
""")
        self.assertNotIn("err", r)
        self.assertEqual(r["add"]["id"], "r1w1")
        self.assertEqual(r["add"]["handles"], 1)
        self.assertEqual(r["add"]["sent"]["region_id"], "r1")
        self.assertAlmostEqual(r["add"]["sent"]["anchors"][0]["timeline_time"], 4.0)
        self.assertAlmostEqual(r["add"]["sent"]["anchors"][0]["source_time"], 3.0)
        self.assertEqual(r["move"]["sentTo"], "r1w1")
        self.assertEqual(r["move"]["id"], "r1w2")
        self.assertEqual(r["move"]["handles"], 1)
        self.assertAlmostEqual(r["move"]["times"][0], 4.01)
        self.assertEqual(r["move"]["hist"], 2)
        self.assertEqual(r["move"]["toasts"], [])
        self.assertEqual(r["undo1"]["id"], "r1w1")
        self.assertAlmostEqual(r["undo1"]["times"][0], 4.0)
        self.assertEqual((r["undo2"]["id"], r["undo2"]["times"], r["undo2"]["handles"]), ("r1", [], 0))
        self.assertEqual(r["redo1"]["id"], "r1w1")
        self.assertEqual(r["redo2"]["id"], "r1w2")
        self.assertAlmostEqual(r["redo2"]["times"][0], 4.01)
        self.assertEqual(r["redo2"]["toasts"], ["Redo: Warp Lead (+10 ms)"])
        self.assertEqual(r["clear"]["last"], ["r1w2"])
        self.assertEqual(r["clear"]["handles"], 0)

    def test_first_anchor_is_refused_when_the_file_offset_is_unknown(self):
        r = run_engine_js(self, "globalThis.noTakeList = true;" + E2E_SETUP + r"""
(async function () {
  render(); await wait();
  await view.overlay._l.dblclick[0]({ clientX: 200, target: view.overlay }); await wait(40);
  console.log(JSON.stringify({ sent: sets().length, toasts: toasts, hist: S.history.length }));
})().catch(function (e) { console.log(JSON.stringify({ err: String(e && e.stack) })); });
""")
        self.assertEqual(r["sent"], 0)
        self.assertEqual(r["hist"], 0)
        self.assertTrue(any("not known" in t for t in r["toasts"]), r["toasts"])

    def test_sm02_arrow_nudge_and_delete_preserve_handle_focus(self):
        """SM-02: Arrow nudge & Delete keep keyboard focus on the new .warp-handle across renderHandles and remounts."""
        from tests import _jscheck
        cmd = _jscheck.need_runner(self)
        focus_patch = r"""
var docActive = null;
var docDeleteBubbled = 0;
globalThis.document = {
  get activeElement() { return docActive; },
  body: { tag: 'body', classList: { contains: function () { return false; } } },
};
(function () {
  var origH = HX.h;
  HX.h = function (sel, attrs) {
    var el = origH.apply(null, arguments);
    el.contains = function (other) {
      if (!other) return false;
      if (other === el) return true;
      return el.children.some(function (c) { return c && c.contains && c.contains(other); });
    };
    el.querySelector = function (q) {
      var m = q.match(/\[data-idx="([^"]+)"\]/);
      if (m) return el.children.find(function (c) { return c && c.attrs && c.attrs['data-idx'] === m[1]; }) || null;
      return null;
    };
    el.focus = function (opts) { el._focusOpts = opts || null; docActive = el; };
    return el;
  };
})();
"""
        src = (
            ENGINE
            + focus_patch
            + "".join((DAW / "js" / f).read_text(encoding="utf-8") + "\n" for f in ("store.js", "regions.js", "warp.js"))
            + E2E_SETUP
            + r"""
/* Simulate devices.js tearing down old overlay on param regionWarp/regionClearWarp */
HX.on('param', function (op) {
  if ((op.param === 'regionWarp' || op.param === 'regionClearWarp') && S.ui.bottom === 'clip' && op.key === S.ui.clipId) {
    if (view && view.overlay) { view.overlay.isConnected = false; docActive = document.body; }
    render();
  }
});
S.ui.bottom = 'clip';
(async function () {
  eng.warp.r1 = [
    { source_time: 1.0, timeline_time: 3.0 },
    { source_time: 3.0, timeline_time: 5.0 }
  ];
  render(); await wait(60);
  var h0 = handles()[0];
  h0.focus();
  /* Dispatch ArrowRight like a real browser: focus is on h0 */
  var arrowStopped = false;
  h0._l.keydown[0]({ key: 'ArrowRight', altKey: false, preventDefault: function () {}, stopPropagation: function () { arrowStopped = true; } });
  await wait(80);
  var activeAfterArrow = docActive;
  var activeIdxAfterArrow = activeAfterArrow && activeAfterArrow.attrs && activeAfterArrow.attrs['data-idx'];
  var activeIsNewHandle = !!(activeAfterArrow && activeAfterArrow !== h0 && activeAfterArrow.classList && activeAfterArrow.classList.contains('warp-handle'));
  var focusOpts = activeAfterArrow && activeAfterArrow._focusOpts;

  /* Now press Delete on the currently focused handle (should NOT bubble to arrange clip delete!) */
  var delStopped = false, delPrevented = false;
  if (docActive && docActive._l && docActive._l.keydown && docActive._l.keydown[0]) {
    docActive._l.keydown[0]({
      key: 'Delete', altKey: false,
      preventDefault: function () { delPrevented = true; },
      stopPropagation: function () { delStopped = true; }
    });
  } else {
    docDeleteBubbled++;
  }
  await wait(80);
  var activeAfterDel = docActive;
  var activeIdxAfterDel = activeAfterDel && activeAfterDel.attrs && activeAfterDel.attrs['data-idx'];
  console.log(JSON.stringify({
    arrowStopped: arrowStopped,
    activeIdxAfterArrow: activeIdxAfterArrow,
    activeIsNewHandle: activeIsNewHandle,
    focusOpts: focusOpts,
    delStopped: delStopped,
    delPrevented: delPrevented,
    docDeleteBubbled: docDeleteBubbled,
    handlesAfterDel: handles().length,
    activeIdxAfterDel: activeIdxAfterDel,
    clipStillExists: !!HX.findClip(S.ui.clipId),
    remainingTime: times()[0]
  }));
})().catch(function (e) { console.log(JSON.stringify({ err: String(e && e.stack) })); });
"""
        )
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(src, encoding="utf-8")
            proc = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        r = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertNotIn("err", r)
        self.assertTrue(r["arrowStopped"])
        self.assertTrue(r["activeIsNewHandle"])
        self.assertEqual(r["activeIdxAfterArrow"], "0")
        self.assertEqual(r["focusOpts"], {"preventScroll": True})
        self.assertTrue(r["delStopped"])
        self.assertTrue(r["delPrevented"])
        self.assertEqual(r["docDeleteBubbled"], 0)
        self.assertEqual(r["handlesAfterDel"], 1)
        self.assertEqual(r["activeIdxAfterDel"], "0")
        self.assertTrue(r["clipStillExists"])
        self.assertAlmostEqual(r["remainingTime"], 5.0)


if __name__ == "__main__":
    unittest.main()
