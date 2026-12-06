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
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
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


if __name__ == "__main__":
    unittest.main()
