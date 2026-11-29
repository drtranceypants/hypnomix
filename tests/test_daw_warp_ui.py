"""Ableton Live 12 On-Clip Warp Markers UI & Warp Modes (js/warp_ui.js, HX.warp):
- Warp toggle + Warp Mode selector (Beats, Tones, Texture, Re-Pitch, Complex, Complex Pro with Formants % and Envelope).
- Yellow warp marker model (clip.warpMarkers = [{ sourceBeat, targetBeat }]), addMarker, moveMarker, removeMarker
  clamped monotonically so markers never cross.
- Single reversible undo steps via HX.commit, wired to region_set_warp when connected.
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
    src = STANDINS + (DAW / "js" / "warp_ui.js").read_text(encoding="utf-8") + "\n" + body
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
        var toggle = wrap.kids[0], modeSel = wrap.kids[1], cproBox = wrap.kids[3];
        var modes = modeSel.kids.map(function (o) { return o.attrs.value; });
        var beforeHidden = cproBox.hidden;
        HX.warp.setWarped(c, true);
        HX.warp.setMode(c, 'Complex Pro');
        var afterHidden = cproBox.hidden;
        HX.warp.setComplexProParams(c, { formants: 65, envelope: 180 });
        var state = { formants: c.warpFormants, envelope: c.warpEnvelope, mode: c.warpMode, warped: c.warped };
        HX.undoLast();
        var afterUndo = { formants: c.warpFormants, envelope: c.warpEnvelope };
        console.log(JSON.stringify({ modes: modes, beforeHidden: beforeHidden, afterHidden: afterHidden, state: state, afterUndo: afterUndo }));
        """)
        self.assertEqual(res["modes"], ["Beats", "Tones", "Texture", "Re-Pitch", "Complex", "Complex Pro"])
        self.assertTrue(res["beforeHidden"])
        self.assertFalse(res["afterHidden"])
        self.assertEqual(res["state"], {"formants": 65, "envelope": 180, "mode": "Complex Pro", "warped": True})
        self.assertEqual(res["afterUndo"], {"formants": 100, "envelope": 128})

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
