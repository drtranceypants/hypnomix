"""Ableton Live 12 On-Clip Warp Markers UI & Warp Modes (js/warp_ui.js, HX.warp):
- Warp toggle, + Marker and Complex Pro's Formants % and Envelope; the Live mode name (Beats ... Complex Pro) goes
  through js/warpctl.js (one select, each name played by one engine mode, Re-Pitch = repitch).
- Yellow warp marker model (clip.warpMarkers = [{ sourceBeat, targetBeat }]), addMarker, moveMarker, removeMarker
  clamped monotonically so markers never cross.
- Single reversible undo steps via HX.commit, wired to region_set_warp (valid args: mode is the engine's, anchors are
  seconds into the original file) and region_clear_warp when connected.
- Yellow warp marker flags drawn on warped audio clips in Arrangement (arrange.js)."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
function El(tag) {
  this.tagName = tag; this.kids = []; this.attrs = {}; this.dataset = {}; this.ev = {};
  this.textContent = ''; this.value = ''; this.disabled = false; this.hidden = false; this.style = {};
  var cls = {};
  this.classList = {
    add: function (n) { cls[n] = 1; },
    toggle: function (n, on) { if (on) cls[n] = 1; else delete cls[n]; },
    contains: function (n) { return !!cls[n]; }
  };
}
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.getAttribute = function (k) { return this.attrs[k]; };
El.prototype.append = function () {
  for (var i = 0; i < arguments.length; i++) {
    var k = arguments[i];
    if (k != null) {
      this.kids.push(k);
      if (this.tagName === 'select' && this.kids.length === 1) this.value = k.attrs && k.attrs.value;
    }
  }
};
El.prototype.addEventListener = function (n, f) { this.ev[n] = f; };
var document = { createElement: function (t) { return new El(t); } };
var HX = window.HX = {
  S: { session: { tempo: 120 } },
  mcp: { connected: false, tools: [] },
  arrange: { dirty: false },
  commits: [],
  beatsToSec: function (b) { return b * 0.5; },
};
HX.h = function (sel, attrs) {
  var m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i), el = document.createElement((m && m[1]) || 'div');
  if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, function (_, t, n) { if (t === '.') el.classList.add(n); else el.id = n; });
  for (var k in (attrs || {})) {
    var v = attrs[k];
    if (v == null || v === false) continue;
    if (k === 'text') el.textContent = v;
    else if (k === 'hidden') el.hidden = !!v;
    else if (k === 'style') el.style = v;
    else if (k.startsWith('on') && typeof v === 'function') el.ev[k.slice(2)] = v;
    else el.setAttribute(k, v);
  }
  var kids = Array.prototype.slice.call(arguments, 2).flat();
  for (var i = 0; i < kids.length; i++) if (kids[i] != null) el.append(kids[i]);
  return el;
};
var CLIPS = {};
HX.findClip = function (id) { return CLIPS[id] ? { clip: CLIPS[id], track: { id: 't1' } } : null; };
HX.commit = function (label, ops) {
  HX.commits.push({ label: label, ops: ops });
  ops.forEach(function (o) { HX.opHandlers[o.param].apply(o, o.after); });
};
HX.undoLast = function () {
  var last = HX.commits.pop();
  if (!last) return;
  for (var i = last.ops.length - 1; i >= 0; i--) {
    var o = last.ops[i];
    HX.opHandlers[o.param].apply(o, o.before);
  }
};
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = (STANDINS + (DAW / "js" / "warpctl.js").read_text(encoding="utf-8") + "\n"
           + (DAW / "js" / "warp_ui.js").read_text(encoding="utf-8") + "\n" + body)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class TestDawWarpUi(unittest.TestCase):
    def test_wiring_in_daw_and_docs(self):
        idx = (DAW / "index.html").read_text(encoding="utf-8")
        dev = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        app_md = (ROOT / "docs" / "APP.md").read_text(encoding="utf-8")
        self.assertIn('src="js/warp_ui.js"', idx)
        self.assertIn("HX.warp.inspectorRows", dev)
        self.assertIn("HX.warp.drawArrangeFlags", arr)
        self.assertIn("Complex Pro", wiki)
        self.assertIn("daw/js/warp_ui.js", app_md)

    def test_warp_modes_and_complex_pro_controls(self):
        res = run_js(self, r"""
        var c = CLIPS.c1 = { id: 'c1', name: 'Vox', kind: 'audio', start: 0, len: 8 };
        var rows = HX.warp.inspectorRows({ id: 't1' }, c);
        var wrap = rows[1];
        var toggle = wrap.kids[0], cproBox = wrap.kids[2];
        var selects = wrap.kids.filter(function (k) { return k.tagName === 'select'; }).length;
        var beforeHidden = cproBox.hidden;
        HX.warp.setWarped(c, true);
        HX.warp.setMode(c, 'Complex Pro');
        var afterHidden = cproBox.hidden;
        HX.warp.setComplexProParams(c, { formants: 65, envelope: 180 });
        var cpro = HX.commits[HX.commits.length - 1].ops[0];
        var state = { formants: c.warpFormants, envelope: c.warpEnvelope, name: HX.warpctl.liveName(c), mode: c.warpMode || 'smooth', warped: c.warped, commits: HX.commits.length };
        HX.undoLast();
        var afterUndo = { formants: c.warpFormants, envelope: c.warpEnvelope };
        HX.warp.setMode(c, 'Re-Pitch');
        var rp = HX.commits[HX.commits.length - 1];
        console.log(JSON.stringify({ selects: selects, beforeHidden: beforeHidden, afterHidden: afterHidden, state: state, afterUndo: afterUndo,
          cproCall: HX.opHandlers.warpComplexPro.call(cpro, cpro.after), cproEngineUndo: HX.opHandlers.warpComplexPro.undo === undefined,
          rp: { label: rp.label, param: rp.ops[0].param, after: rp.ops[0].after, liveAfter: rp.ops[0].liveAfter,
                call: HX.opHandlers.regionWarpMode.call(rp.ops[0], 'repitch') },
          rpState: { name: c.abletonWarpMode, mode: c.warpMode, shown: HX.warpctl.liveName(c) } }));
        """)
        self.assertEqual(res["selects"], 0)                     # the one Mode select is warpctl's
        self.assertTrue(res["beforeHidden"])
        self.assertFalse(res["afterHidden"])
        # Complex Pro is the engine's smooth mode, as the clip already was: only the name changes, no engine step
        self.assertEqual(res["state"], {"formants": 65, "envelope": 180, "name": "Complex Pro", "mode": "smooth", "warped": True, "commits": 2})
        self.assertEqual(res["afterUndo"], {"formants": 100, "envelope": 128})
        self.assertIsNone(res["cproCall"])                     # formants are not sent: the engine has none
        self.assertTrue(res["cproEngineUndo"])
        self.assertEqual(res["rp"]["param"], "regionWarpMode")
        self.assertEqual((res["rp"]["after"], res["rp"]["liveAfter"]), ("repitch", "Re-Pitch"))
        self.assertEqual(res["rp"]["call"], {"tool": "region_set_warp_mode", "args": {"region_id": "c1", "mode": "repitch"}})
        self.assertEqual(res["rpState"], {"name": "Re-Pitch", "mode": "repitch", "shown": "Re-Pitch"})

    def test_engine_args_are_valid_region_set_warp_and_clear(self):
        res = run_js(self, r"""
        HX.mcp.connected = true; HX.mcp.tools = ['region_set_warp', 'region_clear_warp', 'region_set_follow_tempo'];
        /* the region starts 10 s into its file (warp.js reads that from take_list) */
        HX.warp.sourceOffset = function () { return 10; };
        var c = CLIPS['42'] = { id: '42', name: 'Gtr', kind: 'audio', real: true, start: 4, len: 8, warped: true,
          warpMode: 'mixed', warpEngine: 'live', warpMarkers: [{ sourceBeat: 2, targetBeat: 2.5 }, { sourceBeat: 6, targetBeat: 6 }] };
        var set = HX.opHandlers.warpMarkers.call({ key: '42' }, c.warpMarkers);
        var on = HX.opHandlers.warpToggle.call({ key: '42' }, true);
        var off = HX.opHandlers.warpToggle.call({ key: '42' }, false);
        c.warpMarkers = [];
        var bare = HX.opHandlers.warpToggle.call({ key: '42' }, true);
        var old = CLIPS['43'] = { id: '43', kind: 'audio', warpMode: 'Beats' };
        HX.warp.ensureWarpState(old);
        console.log(JSON.stringify({ set: set, on: on, off: off, bare: bare, old: { name: old.abletonWarpMode, mode: old.warpMode } }));
        """)
        a = res["set"]["args"]
        self.assertEqual(res["set"]["tool"], "region_set_warp")
        self.assertEqual(sorted(a), ["anchors", "mode", "region_id"])          # only what the engine takes
        self.assertEqual(a["mode"], "mixed")                                     # Tones -> mixed
        # beats at 120 BPM (0.5 s): source = 10 s + 2 beats = 11 s, timeline = (4 + 2.5) beats = 3.25 s
        self.assertEqual(a["anchors"][0], {"source_time": 11.0, "timeline_time": 3.25})
        self.assertEqual(a["anchors"][1], {"source_time": 13.0, "timeline_time": 5.0})
        self.assertEqual(res["on"]["tool"], "region_set_warp")
        self.assertEqual(res["off"], {"tool": "region_clear_warp", "args": {"region_id": "42"}})
        # warping a clip with no markers: an unmoved anchor at each end (warped, nothing moved)
        self.assertEqual(res["bare"]["args"]["anchors"], [{"source_time": 10.0, "timeline_time": 2.0}, {"source_time": 14.0, "timeline_time": 6.0}])
        self.assertEqual(res["old"], {"name": "Beats", "mode": "crisp"})

    def test_monotonic_markers_and_reversible_undo(self):
        res = run_js(self, r"""
        var c = CLIPS.c1 = { id: 'c1', name: 'Drums', kind: 'audio', start: 4, len: 8 };
        HX.warp.addMarker(c, 2, 2);
        HX.warp.addMarker(c, 6, 6);
        /* attempt to move marker 0 past marker 1 -> must clamp monotonically below 6 */
        var mv = HX.warp.moveMarker(c, 0, 7.5);
        var moved = c.warpMarkers.slice();
        /* undo move -> marker 0 returns to 2 */
        HX.undoLast();
        var undoneMove = c.warpMarkers.slice();
        /* remove marker 0, then undo */
        HX.warp.removeMarker(c, 0);
        var afterRemove = c.warpMarkers.slice();
        HX.undoLast();
        var afterUndoRemove = c.warpMarkers.slice();
        /* check MCP region_set_warp call shape */
        var call = HX.opHandlers.warpMarkers.call({ key: 'c1' }, c.warpMarkers);
        console.log(JSON.stringify({ mv: mv.ok, moved: moved, undoneMove: undoneMove, afterRemove: afterRemove, afterUndoRemove: afterUndoRemove, call: call }));
        """)
        self.assertTrue(res["mv"])
        self.assertLess(res["moved"][0]["targetBeat"], res["moved"][1]["targetBeat"])
        self.assertAlmostEqual(res["moved"][0]["targetBeat"], 5.99, places=2)
        self.assertEqual(res["undoneMove"][0]["targetBeat"], 2)
        self.assertEqual(len(res["afterRemove"]), 1)
        self.assertEqual(len(res["afterUndoRemove"]), 2)
        self.assertEqual(res["call"]["tool"], "region_set_warp")
        self.assertEqual(res["call"]["args"]["region_id"], "c1")
        self.assertEqual(len(res["call"]["args"]["anchors"]), 2)

    def test_draw_arrange_yellow_flags(self):
        res = run_js(self, r"""
        var c = { id: 'c1', kind: 'audio', start: 0, len: 8, warped: true, warpMarkers: [{ sourceBeat: 2, targetBeat: 2 }, { sourceBeat: 6, targetBeat: 6 }] };
        var ops = [];
        var ctx = {
          save: function () { ops.push('save'); },
          restore: function () { ops.push('restore'); },
          beginPath: function () {},
          moveTo: function () {},
          lineTo: function () {},
          closePath: function () {},
          stroke: function () { ops.push('stroke:' + this.strokeStyle); },
          fill: function () { ops.push('fill:' + this.fillStyle); },
        };
        HX.warp.drawArrangeFlags(ctx, c, 100, 10, 200, 40);
        console.log(JSON.stringify({ ops: ops }));
        """)
        fills = [o for o in res["ops"] if o.startswith("fill:")]
        self.assertEqual(len(fills), 2)
        self.assertTrue(all(f == "fill:#f2c94c" for f in fills))

    def test_sm03_full_sync_across_overlay_follow_clear_and_reload(self):
        """SM-03: warp.js overlay handles, warp_ui.js clip.warpMarkers/chips, Follow tempo, Clear warp, and reload stay 100% synced."""
        from tests import _jscheck
        cmd = _jscheck.need_runner(self)
        harness = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
globalThis.localStorage = { getItem: function () { return null; }, setItem: function () {} };
globalThis.requestAnimationFrame = function (f) { setTimeout(f, 0); };
function mkEl(tag) {
  var _txt = '';
  var el = {
    nodeType: 1,
    tagName: String(tag || 'div').toUpperCase(), kids: [], children: [], attrs: {}, dataset: {},
    style: { setProperty: function (k, v) { this[k] = v; } },
    hidden: false, disabled: false, value: '', isConnected: true, clientWidth: 400,
    classList: {
      _s: new Set(),
      add: function (n) { this._s.add(n); },
      remove: function (n) { this._s.delete(n); },
      toggle: function (n, on) { if (on) this._s.add(n); else this._s.delete(n); },
      contains: function (n) { return this._s.has(n); }
    },
    _l: {},
    addEventListener: function (ev, fn) { (this._l[ev] = this._l[ev] || []).push(fn); },
    removeEventListener: function () {},
    setAttribute: function (k, v) { this.attrs[k] = String(v); },
    getAttribute: function (k) { return this.attrs[k]; },
    append: function () {
      for (var i = 0; i < arguments.length; i++) {
        var k = arguments[i];
        if (k != null) {
          this.kids.push(k);
          this.children.push(k);
          if (this.tagName === 'SELECT' && this.kids.length === 1 && k.attrs) this.value = k.attrs.value;
        }
      }
    },
    replaceChild: function () {},
    querySelector: function () { return null; },
    focus: function () {},
    getBoundingClientRect: function () { return { left: 0, width: 400 }; },
  };
  Object.defineProperty(el, 'textContent', {
    get: function () { return _txt; },
    set: function (v) { _txt = String(v == null ? '' : v); if (_txt === '') { this.kids = []; this.children = []; } }
  });
  Object.defineProperty(el, 'innerHTML', {
    set: function () { this.kids = []; this.children = []; },
    get: function () { return ''; }
  });
  return el;
}
var document = { createElement: mkEl, createTextNode: function (s) { return { nodeType: 3, textContent: String(s) }; } };
globalThis.document = document;
var subs = {}, toasts = [], calls = [];
var eng = {
  regions: [{ regionId: 'r1', name: 'Lead', startSample: 48000 * 2, lengthSamples: 48000 * 4, type: 'audio', warped: false, followTempo: false }],
  warp: {},
  follow: {},
  mode: {},
  wipeOnFollow: true,
};
var HX = window.HX = {
  on: function (ev, fn) { (subs[ev] = subs[ev] || []).push(fn); },
  emit: function (ev, d) { (subs[ev] || []).forEach(function (f) { f(d); }); },
  toast: function (m) { toasts.push(m); },
  arrange: { dirty: false },
  PEAK_RES: 16,
  dbToGain: function () { return 1; },
  hash: function () { return 1; },
  clamp: function (v, a, b) { return v < a ? a : v > b ? b : v; },
  modalOpen: function () { return false; },
  mcp: {
    connected: true,
    tools: ['region_get_warp', 'region_set_warp', 'region_clear_warp', 'region_set_follow_tempo', 'region_set_warp_mode', 'take_list'],
    has: function (t) { return this.tools.indexOf(t) >= 0; },
    trackRegions: function () { return Promise.resolve({ regions: JSON.parse(JSON.stringify(eng.regions)) }); },
    call: function (tool, args) {
      calls.push([tool, JSON.parse(JSON.stringify(args))]);
      if (tool === 'region_get_warp') {
        var rid = args.region_id;
        var a = eng.warp[rid] || [];
        var f = !!eng.follow[rid];
        return Promise.resolve({ regionId: rid, warped: !!(a.length || f), engine: (a.length || f) ? 'live' : null, followTempo: f, mode: eng.mode[rid] || 'smooth', anchors: a.slice() });
      }
      if (tool === 'region_set_warp') {
        var rid2 = args.region_id;
        var a2 = (args.anchors || []).slice();
        eng.warp[rid2] = a2;
        if (args.mode) eng.mode[rid2] = args.mode;
        eng.regions[0].warped = a2.length > 0 || !!eng.follow[rid2];
        eng.regions[0].warpEngine = eng.regions[0].warped ? 'live' : null;
        return Promise.resolve({ regionId: rid2, previousRegionId: rid2, warped: a2.length > 0, anchors: a2 });
      }
      if (tool === 'region_clear_warp') {
        var rid3 = args.region_id;
        eng.warp[rid3] = [];
        eng.follow[rid3] = false;
        eng.regions[0].warped = false;
        eng.regions[0].followTempo = false;
        eng.regions[0].warpEngine = null;
        return Promise.resolve({ regionId: rid3, previousRegionId: rid3, warped: false, anchors: [] });
      }
      if (tool === 'region_set_follow_tempo') {
        var rid4 = args.region_id;
        eng.follow[rid4] = !!args.on;
        eng.regions[0].followTempo = !!args.on;
        if (args.on) {
          if (eng.wipeOnFollow) eng.warp[rid4] = [];
          eng.regions[0].warped = true;
          eng.regions[0].warpEngine = 'live';
        }
        return Promise.resolve({ regionId: rid4, followTempo: !!args.on });
      }
      if (tool === 'region_get_info') return Promise.resolve({});
      if (tool === 'take_list') {
        return Promise.resolve({ sampleRate: 48000, takes: [], comp: { id: 'p1', regions: eng.regions.map(function (g) {
          return { id: g.regionId, positionSamples: g.startSample, lengthSamples: g.lengthSamples, startSamples: 48000 };
        }) } });
      }
      return Promise.resolve({});
    },
  },
};
"""
        scripts = "".join((DAW / "js" / f).read_text(encoding="utf-8") + "\n"
                          for f in ("util.js", "store.js", "regions.js", "warp.js", "warpctl.js", "warp_ui.js"))
        body = r"""
var S = HX.S;
S.session = { name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 64, tracks: [{ id: 't1', name: 'Lead', kind: 'audio', real: true, clips: [] }], returns: [], master: null };
S.session.tracks[0].clips = eng.regions.map(function (g) { return HX.regionToClip(g, 48000, 120); });
S.ui.clipId = 'r1'; S.ui.trackId = 't1'; S.ui.bottom = 'clip';
var view = null, rows = null, markerListEl = null, ctlRows = null;
function renderAll() {
  var f = HX.findClip(S.ui.clipId); if (!f) return;
  ctlRows = HX.warpctl.rows(f.track, f.clip);
  rows = HX.warp.inspectorRows(f.track, f.clip);
  markerListEl = rows[1].kids[3];
  view = HX.warp.mountClip(HX.h('div.clipd'), HX.h('canvas'), f.track, f.clip);
}
/* util.js replaces HX.on/HX.emit? Only HX.on is defined in util.js, emit is below; re-register after util.js */
if (!HX.emit) {
  var _bus = {};
  var _origOn = HX.on;
  HX.on = function (ev, fn) { (_bus[ev] = _bus[ev] || []).push(fn); return _origOn ? _origOn(ev, fn) : function () {}; };
  HX.emit = function (ev, d) { (_bus[ev] || []).forEach(function (f) { f(d); }); };
}
/* Mirror devices.js re-rendering Clip tab on param regionWarp/regionClearWarp & regions */
HX.on('param', function (op) {
  if ((op.param === 'regionWarp' || op.param === 'regionClearWarp') && S.ui.bottom === 'clip' && op.key === S.ui.clipId) {
    if (view && view.overlay) view.overlay.isConnected = false;
    renderAll();
  }
});
HX.on('regions', function () {
  if (S.ui.bottom === 'clip') {
    if (view && view.overlay) view.overlay.isConnected = false;
    renderAll();
  }
});
function wait(ms) { return new Promise(function (r) { setTimeout(r, ms || 30); }); }
function handlesCount() { return view ? view.overlay.children.filter(function (e) { return e.attrs && e.attrs['data-idx'] !== undefined; }).length : -1; }
function chipsCount() { return markerListEl ? markerListEl.children.length : -1; }

(async function () {
  var out = {};
  renderAll(); await wait(40);

  /* 1. Overlay double-click adds engine anchor + handle AND syncs clip.warpMarkers + yellow chips */
  await view.overlay._l.dblclick[0]({ clientX: 200, target: view.overlay }); await wait(60);
  var c1 = HX.findClip('r1').clip;
  out.afterDbl = {
    handles: handlesCount(),
    markers: c1.warpMarkers.length,
    chips: chipsCount(),
    warped: c1.warped,
    m0: c1.warpMarkers[0],
    engLen: (eng.warp.r1 || []).length
  };

  /* 2. Follow tempo ON wipes engine anchors -> handlesCount: 0 AND yellow chips / clip.warpMarkers sync to 0 */
  var followBtn = ctlRows[3].kids[0];
  await followBtn._l.click[0]({}); await wait(60);
  var c2 = HX.findClip('r1').clip;
  out.afterFollow = {
    warped: c2.warped,
    followTempo: c2.followTempo,
    handles: handlesCount(),
    markers: c2.warpMarkers.length,
    chips: chipsCount(),
    engLen: (eng.warp.r1 || []).length
  };

  /* 3. Add a marker via overlay, then Clear warp -> engine, handles, markers, chips all become 0 */
  await view.overlay._l.dblclick[0]({ clientX: 100, target: view.overlay }); await wait(60);
  await view.overlay._l.dblclick[0]({ clientX: 300, target: view.overlay }); await wait(60);
  out.beforeClear = { handles: handlesCount(), markers: HX.findClip('r1').clip.warpMarkers.length, chips: chipsCount() };
  view.clearBtn._l.click[0]({}); await wait(60);
  var c3 = HX.findClip('r1').clip;
  out.afterClear = {
    handles: handlesCount(),
    markers: c3.warpMarkers.length,
    chips: chipsCount(),
    warped: c3.warped,
    engLen: (eng.warp.r1 || []).length
  };

  /* 4. Simulate reload from engine with 2 anchors -> both handles (2) and clip.warpMarkers / yellow chips (2) populate */
  eng.warp.r1 = [
    { source_time: 1.5, timeline_time: 2.5 },
    { source_time: 4.0, timeline_time: 5.0 }
  ];
  eng.regions[0].warped = true; eng.regions[0].warpEngine = 'live';
  HX.emit('session');
  S.session.tracks[0].clips = eng.regions.map(function (g) { return HX.regionToClip(g, 48000, 120); });
  renderAll(); await wait(60);
  var c4 = HX.findClip('r1').clip;
  out.afterReload = {
    handles: handlesCount(),
    markers: c4.warpMarkers.length,
    chips: chipsCount(),
    m0: c4.warpMarkers[0],
    m1: c4.warpMarkers[1]
  };

  /* 5. Warp On with boundary anchors [0, len], then + Marker in Clip Inspector works cleanly */
  view.clearBtn._l.click[0]({}); await wait(60);
  var warpToggleBtn = rows[1].kids[0];
  var addMarkerBtn = rows[1].kids[1];
  await warpToggleBtn._l.click[0]({}); await wait(60);
  var afterWarpOn = { handles: handlesCount(), markers: HX.findClip('r1').clip.warpMarkers.length, chips: chipsCount() };
  await addMarkerBtn._l.click[0]({}); await wait(60);
  out.warpOnThenAdd = {
    beforeAdd: afterWarpOn,
    afterAdd: { handles: handlesCount(), markers: HX.findClip('r1').clip.warpMarkers.length, chips: chipsCount() }
  };

  console.log(JSON.stringify(out));
})().catch(function (e) { console.log(JSON.stringify({ err: String(e && e.stack) })); });
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(harness + scripts + body, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertNotIn("err", res)

        # 1. Overlay dblclick
        self.assertEqual(res["afterDbl"]["handles"], 1)
        self.assertEqual(res["afterDbl"]["markers"], 1)
        self.assertEqual(res["afterDbl"]["chips"], 1)
        self.assertEqual(res["afterDbl"]["engLen"], 1)
        self.assertTrue(res["afterDbl"]["warped"])
        self.assertAlmostEqual(res["afterDbl"]["m0"]["targetBeat"], 4.0)
        self.assertAlmostEqual(res["afterDbl"]["m0"]["sourceBeat"], 4.0)

        # 2. Follow tempo ON
        self.assertTrue(res["afterFollow"]["warped"])
        self.assertTrue(res["afterFollow"]["followTempo"])
        self.assertEqual(res["afterFollow"]["handles"], 0)
        self.assertEqual(res["afterFollow"]["markers"], 0)
        self.assertEqual(res["afterFollow"]["chips"], 0)
        self.assertEqual(res["afterFollow"]["engLen"], 0)

        # 3. Clear warp
        self.assertEqual(res["beforeClear"], {"handles": 2, "markers": 2, "chips": 2})
        self.assertEqual(res["afterClear"], {"handles": 0, "markers": 0, "chips": 0, "warped": False, "engLen": 0})

        # 4. Reload (clip starts at beat 4 / 2.0s, take_list offset = 1.0s; anchors at 2.5s / 5.0s -> beats 1.0 / 6.0)
        self.assertEqual(res["afterReload"]["handles"], 2)
        self.assertEqual(res["afterReload"]["markers"], 2)
        self.assertEqual(res["afterReload"]["chips"], 2)
        self.assertAlmostEqual(res["afterReload"]["m0"]["sourceBeat"], 1.0)
        self.assertAlmostEqual(res["afterReload"]["m0"]["targetBeat"], 1.0)
        self.assertAlmostEqual(res["afterReload"]["m1"]["sourceBeat"], 6.0)
        self.assertAlmostEqual(res["afterReload"]["m1"]["targetBeat"], 6.0)

        # 5. Warp On then + Marker
        self.assertEqual(res["warpOnThenAdd"]["beforeAdd"], {"handles": 2, "markers": 2, "chips": 2})
        self.assertEqual(res["warpOnThenAdd"]["afterAdd"], {"handles": 3, "markers": 3, "chips": 3})

    def test_sm03_demo_mode_sync_and_chip_remove(self):
        """SM-03: Demo mode overlay dblclick, + Marker, chip remove to 0, Follow tempo off, and Clear warp stay synced."""
        from tests import _jscheck
        cmd = _jscheck.need_runner(self)
        src = (
            """
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
globalThis.localStorage = { getItem: function () { return null; }, setItem: function () {} };
globalThis.requestAnimationFrame = function (f) { setTimeout(f, 0); };
function mkEl(tag) {
  var _txt = '';
  var el = {
    nodeType: 1, tagName: String(tag || 'div').toUpperCase(), kids: [], children: [], attrs: {}, dataset: {},
    style: { setProperty: function (k, v) { this[k] = v; } },
    hidden: false, disabled: false, value: '', isConnected: true, clientWidth: 400,
    classList: {
      _s: new Set(), add: function (n) { this._s.add(n); }, remove: function (n) { this._s.delete(n); },
      toggle: function (n, on) { if (on) this._s.add(n); else this._s.delete(n); }, contains: function (n) { return this._s.has(n); }
    },
    _l: {}, addEventListener: function (ev, fn) { (this._l[ev] = this._l[ev] || []).push(fn); },
    removeEventListener: function () {}, setAttribute: function (k, v) { this.attrs[k] = String(v); },
    getAttribute: function (k) { return this.attrs[k]; },
    append: function () { for (var i = 0; i < arguments.length; i++) { var k = arguments[i]; if (k != null) { this.kids.push(k); this.children.push(k); } } },
    replaceChild: function () {}, querySelector: function () { return null; }, focus: function () {},
    getBoundingClientRect: function () { return { left: 0, width: 400 }; },
  };
  Object.defineProperty(el, 'textContent', {
    get: function () { return _txt; },
    set: function (v) { _txt = String(v == null ? '' : v); if (_txt === '') { this.kids = []; this.children = []; } }
  });
  Object.defineProperty(el, 'innerHTML', { set: function () { this.kids = []; this.children = []; }, get: function () { return ''; } });
  return el;
}
var document = { createElement: mkEl, createTextNode: function (s) { return { nodeType: 3, textContent: String(s) }; } };
globalThis.document = document;
var HX = window.HX = {
  toast: function () {}, arrange: { dirty: false }, PEAK_RES: 16, dbToGain: function () { return 1; },
  hash: function () { return 1; }, clamp: function (v, a, b) { return v < a ? a : v > b ? b : v; },
  modalOpen: function () { return false; }, mcp: { connected: false, tools: [], has: function () { return false; } }
};
"""
            + "".join((DAW / "js" / f).read_text(encoding="utf-8") + "\n"
                      for f in ("util.js", "mock.js", "store.js", "regions.js", "warp.js", "warpctl.js", "warp_ui.js"))
            + r"""
var S = HX.S;
HX.mockWarp.reset();
S.session = { name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 64,
  tracks: [{ id: 't1', name: 'Lead', kind: 'audio', real: false, clips: [{ id: 'c1', name: 'Vox', kind: 'audio', real: false, start: 0, len: 8 }] }],
  returns: [], master: null };
S.ui.clipId = 'c1'; S.ui.trackId = 't1'; S.ui.bottom = 'clip';
var f = HX.findClip('c1');
var rows = HX.warp.inspectorRows(f.track, f.clip);
var markerListEl = rows[1].kids[3];
var addBtn = rows[1].kids[1];
var view = HX.warp.mountClip(HX.h('div.clipd'), HX.h('canvas'), f.track, f.clip);
function hCnt() { return view.overlay.children.filter(function (e) { return e.attrs && e.attrs['data-idx'] !== undefined; }).length; }
function cCnt() { return markerListEl.children.length; }
(async function () {
  await view.overlay._l.dblclick[0]({ clientX: 200, target: view.overlay });
  var s1 = { handles: hCnt(), markers: f.clip.warpMarkers.length, chips: cCnt(), mock: HX.mockWarp.region_get_warp({ region_id: 'c1' }).anchors.length };
  await addBtn._l.click[0]({});
  var s2 = { handles: hCnt(), markers: f.clip.warpMarkers.length, chips: cCnt(), mock: HX.mockWarp.region_get_warp({ region_id: 'c1' }).anchors.length };
  /* Remove both chips via chip X button */
  await markerListEl.children[1].children[1]._l.click[0]({});
  await markerListEl.children[0].children[1]._l.click[0]({});
  var s3 = { handles: hCnt(), markers: f.clip.warpMarkers.length, chips: cCnt(), warped: f.clip.warped, mock: HX.mockWarp.region_get_warp({ region_id: 'c1' }).anchors.length };
  console.log(JSON.stringify({ s1: s1, s2: s2, s3: s3 }));
})();
"""
        )
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(res["s1"], {"handles": 1, "markers": 1, "chips": 1, "mock": 1})
        self.assertEqual(res["s2"], {"handles": 2, "markers": 2, "chips": 2, "mock": 2})
        self.assertEqual(res["s3"], {"handles": 0, "markers": 0, "chips": 0, "warped": False, "mock": 0})

    def test_r_b3_4_clear_warp_undo_restores_cached_anchors_and_clip_markers(self):
        """R-B3-4: Undoing Clear warp must restore cached anchors and Clip Inspector markers (not wipe to [])."""
        from tests import _jscheck
        cmd = _jscheck.need_runner(self)
        src = (
            """
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
globalThis.localStorage = { getItem: function () { return null; }, setItem: function () {} };
globalThis.requestAnimationFrame = function (f) { setTimeout(f, 0); };
var document = {
  createElement: function (tag) {
    return {
      nodeType: 1, tagName: String(tag || 'div').toUpperCase(), kids: [], children: [], attrs: {}, dataset: {},
      style: { setProperty: function (k, v) { this[k] = v; } }, hidden: false, disabled: false, value: '',
      classList: { _s: new Set(), add: function () {}, remove: function () {}, toggle: function () {}, contains: function () { return false; } },
      addEventListener: function () {}, removeEventListener: function () {}, setAttribute: function () {}, getAttribute: function () { return null; },
      append: function () {}, focus: function () {},
    };
  },
  createTextNode: function (s) { return { nodeType: 3, textContent: String(s) }; },
  querySelector: function () { return null; },
  querySelectorAll: function () { return []; }
};
globalThis.document = document;
var spb = 24000;
var engAnchors = [{ source_time: 0.5, timeline_time: 0.5 }, { source_time: 1.5, timeline_time: 1.7 }];
var engFollow = true;
var undo = [], redo = [];
var subs = {};
var HX = window.HX = {
  on: function (e, f) { (subs[e] = subs[e] || []).push(f); },
  emit: function (e, d) { (subs[e] || []).forEach(function (f) { f(d); }); },
  toast: function () {}, arrange: { dirty: false }, PEAK_RES: 16, dbToGain: function () { return 1; },
  hash: function () { return 1; }, clamp: function (v, a, b) { return v < a ? a : v > b ? b : v; },
  modalOpen: function () { return false; },
  mcp: {
    connected: true,
    tools: ['region_get_warp', 'region_set_warp', 'region_clear_warp', 'region_get_info', 'track_get_regions', 'session_undo', 'session_redo'],
    has: function (t) { return this.tools.indexOf(t) >= 0; },
    trackRegions: function () {
      return Promise.resolve({ regions: [{ regionId: 'r1', name: 'C', type: 'audio', startSample: 0, lengthSamples: 4 * spb, warped: engAnchors.length > 0, followTempo: engFollow }] });
    },
    call: function (tool) {
      if (tool === 'region_get_info') return Promise.resolve({ gainDb: 0 });
      if (tool === 'region_get_warp') return Promise.resolve({ regionId: 'r1', warped: engAnchors.length > 0, anchors: engAnchors.slice() });
      if (tool === 'region_clear_warp') {
        undo.push({ n: 'clear region warp', a: engAnchors.slice(), f: engFollow });
        redo = [];
        engAnchors = [];
        engFollow = false;
        return Promise.resolve({ regionId: 'r1', anchors: [] });
      }
      if (tool === 'session_undo') {
        var u = undo.pop();
        redo.push({ n: u.n, a: engAnchors.slice(), f: engFollow });
        engAnchors = u.a;
        engFollow = u.f;
        return Promise.resolve({ undoDepthBefore: undo.length + 1, undoDepthAfter: undo.length, nextRedo: u.n });
      }
      if (tool === 'session_redo') {
        var r = redo.pop();
        undo.push({ n: r.n, a: engAnchors.slice(), f: engFollow });
        engAnchors = r.a;
        engFollow = r.f;
        return Promise.resolve({ redoDepthBefore: redo.length + 1, redoDepthAfter: redo.length, nextUndo: r.n });
      }
      return Promise.resolve({});
    },
  },
};
"""
            + "".join((DAW / "js" / f).read_text(encoding="utf-8") + "\n"
                      for f in ("util.js", "store.js", "regions.js", "warp.js", "warpctl.js", "warp_ui.js"))
            + r"""
HX.toast = function () {};
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 32,
  tracks: [{ id: 't1', name: 'G', kind: 'audio', real: true, clips: [{ id: 'r1', name: 'C', kind: 'audio', real: true, start: 0, len: 4, pos: 0, lenS: 4 * spb, warped: true, followTempo: true, warpMarkers: [] }] }],
  returns: [], master: { id: 'm', isMaster: true, clips: [] },
};
(async function () {
  var t = HX.S.session.tracks[0], c = t.clips[0];
  HX.warp.setCached('r1', engAnchors);
  var initial = { cached: HX.warp.getCached('r1').anchors.length, markers: c.warpMarkers.length, warped: !!c.warped };
  await HX.warp.commitClear(t, c);
  var afterClear = { cached: HX.warp.getCached('r1').anchors.length, markers: c.warpMarkers.length, warped: !!c.warped, follow: !!c.followTempo };
  await HX.undo();
  var afterUndo = { eng: engAnchors.length, cached: HX.warp.getCached('r1').anchors.length, markers: c.warpMarkers.length, warped: !!c.warped };
  await HX.redo();
  var afterRedo = { eng: engAnchors.length, cached: HX.warp.getCached('r1').anchors.length, markers: c.warpMarkers.length, warped: !!c.warped };
  console.log(JSON.stringify({ initial: initial, afterClear: afterClear, afterUndo: afterUndo, afterRedo: afterRedo }));
})().catch(function (e) { console.error(e); process.exit(1); });
"""
        )
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(res["initial"], {"cached": 2, "markers": 2, "warped": True})
        self.assertEqual(res["afterClear"], {"cached": 0, "markers": 0, "warped": False, "follow": False})
        self.assertEqual(res["afterUndo"], {"eng": 2, "cached": 2, "markers": 2, "warped": True})
        self.assertEqual(res["afterRedo"], {"eng": 0, "cached": 0, "markers": 0, "warped": False})


if __name__ == "__main__":
    unittest.main()
