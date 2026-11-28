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
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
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


if __name__ == "__main__":
    unittest.main()
