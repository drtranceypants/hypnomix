"""Tests for the Clip view gain envelope editor (hypnomix/app/daw/js/envelope.js)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)


def _run_node(script):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=False, timeout=_timeouts.scaled(120))
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout)


class ClipEnvelopeJS(unittest.TestCase):
    def _harness(self, body):
        util_path = json.dumps(str(ROOT / "js" / "util.js"))
        env_path = json.dumps(str(ROOT / "js" / "envelope.js"))
        return f"""
const fs = require('fs');
const vm = require('vm');
const storage = {{}};
const mockWindow = {{
  devicePixelRatio: 1,
  localStorage: {{
    getItem: (k) => (k in storage ? storage[k] : null),
    setItem: (k, v) => {{ storage[k] = String(v); }},
  }},
}};
mockWindow.window = mockWindow;
const ctx = vm.createContext({{
  window: mockWindow,
  localStorage: mockWindow.localStorage,
  Math, Number, Array, Object, JSON, String, Boolean, Error, Infinity, isFinite,
  console,
}});
vm.runInContext(fs.readFileSync({util_path}, 'utf8'), ctx);
const HX = mockWindow.HX;
HX.S = {{ session: {{ name: 'Demo', sampleRate: 48000, tempo: 120 }} }};
HX.beatsToSec = (b) => b * 60 / HX.S.session.tempo;
HX.css = () => '#e0895d';
const commits = [];
const engineCalls = [];
HX.commit = (label, ops) => {{
  commits.push({{ label, ops }});
  for (const op of ops) {{
    if (op.param === 'regionEnvelope') {{
      engineCalls.push({{
        tool: 'region_set_envelope',
        args: {{ region_id: op.key, points: op.after.enginePoints }},
      }});
    }}
  }}
}};
vm.runInContext(fs.readFileSync({env_path}, 'utf8'), ctx);
const result = (() => {{
  {body}
}})();
console.log(JSON.stringify(result));
"""

    def test_draw_from_known_points_and_readout(self):
        out = _run_node(self._harness("""
const ops = [];
const fakeCtx = {
  save: () => ops.push('save'),
  restore: () => ops.push('restore'),
  beginPath: () => ops.push('beginPath'),
  moveTo: (x, y) => ops.push(['moveTo', Math.round(x), Math.round(y)]),
  lineTo: (x, y) => ops.push(['lineTo', Math.round(x), Math.round(y)]),
  stroke: () => ops.push('stroke'),
  fill: () => ops.push('fill'),
  arc: (x, y, r) => ops.push(['arc', Math.round(x), Math.round(y), r]),
  setLineDash: () => {},
  measureText: (s) => ({ width: s.length * 6 }),
  fillRect: () => ops.push('fillRect'),
  strokeRect: () => ops.push('strokeRect'),
  fillText: (s) => ops.push(['fillText', s]),
};
const track = { id: 't1', name: 'Lead' };
const clip = {
  id: 'r1', name: 'Lead 1', kind: 'audio', len: 8, lenS: 192000,
  envelope: [{ t: 0, db: 0 }, { t: 2, db: -2.0 }, { t: 4, db: 0 }],
  envelopeShape: 's_curve',
};
HX.envelope.setSelected('r1', 1);
HX.envelope.draw(fakeCtx, 400, 100, track, clip);
const arcs = ops.filter((x) => Array.isArray(x) && x[0] === 'arc');
const texts = ops.filter((x) => Array.isArray(x) && x[0] === 'fillText').map((x) => x[1]);
const lineTos = ops.filter((x) => Array.isArray(x) && x[0] === 'lineTo');
return { arcCount: arcs.length, texts, lineToCount: lineTos.length };
"""))
        self.assertEqual(out["arcCount"], 3)
        self.assertTrue(any("-2.0 dB" in t and "2.00 s" in t for t in out["texts"]))
        self.assertGreater(out["lineToCount"], 10)

    def test_add_move_delete_reset_each_make_one_call(self):
        out = _run_node(self._harness("""
const track = { id: 't1', name: 'Lead' };
const clip = { id: 'r2', name: 'Lead 2', kind: 'audio', len: 8, lenS: 192000 };
const rAdd = HX.envelope.addPoint(track, clip, { t: 2.0, db: -1.5 });
const rMove = HX.envelope.movePoint(track, clip, 1, { t: 2.2, db: -2.0 });
const rDel = HX.envelope.deletePoint(track, clip, 1);
const rReset = HX.envelope.resetEnvelope(track, clip);
return {
  addOk: rAdd.ok,
  moveOk: rMove.ok,
  delOk: rDel.ok,
  resetLen: rReset.length,
  callCount: engineCalls.length,
  tools: engineCalls.map((c) => c.tool),
  regionIds: engineCalls.map((c) => c.args.region_id),
  addPtsLen: engineCalls[0].args.points.length,
  resetPts: engineCalls[3].args.points,
};
"""))
        self.assertTrue(out["addOk"])
        self.assertTrue(out["moveOk"])
        self.assertTrue(out["delOk"])
        self.assertEqual(out["resetLen"], 2)
        self.assertEqual(out["callCount"], 4)
        self.assertEqual(out["tools"], ["region_set_envelope"] * 4)
        self.assertEqual(out["regionIds"], ["r2"] * 4)
        self.assertGreater(out["addPtsLen"], 10)
        self.assertEqual(out["resetPts"], [[0, 1], [192000, 1]])

    def test_rule_refusals_too_far_cumulative_and_too_steep(self):
        out = _run_node(self._harness("""
const track = { id: 't1', name: 'Lead' };
const clip = { id: 'r3', name: 'Lead 3', kind: 'audio', len: 8, lenS: 192000 };
/* too far: +4.0 dB from 0 dB original */
const tooFar = HX.envelope.addPoint(track, clip, { t: 2.0, db: 4.0 });
/* too steep: -2.5 dB over 0.2 s -> S-curve peak = pi/2 * 2.5 / 0.2 = 19.6 dB/s >= 7 dB/s */
const tooSteep = HX.envelope.addPoint(track, clip, { t: 0.2, db: -2.5 });
/* valid +2.0 dB move, then cumulative +3.5 dB from original must be refused */
const ok1 = HX.envelope.addPoint(track, clip, { t: 2.0, db: 2.0 });
const cumRefused = HX.envelope.movePoint(track, clip, 1, { t: 2.0, db: 3.5 });
return {
  tooFar,
  tooSteep,
  ok1Ok: ok1.ok,
  cumRefused,
  callCount: engineCalls.length,
};
"""))
        self.assertFalse(out["tooFar"]["ok"])
        self.assertIn("3 dB", out["tooFar"]["error"])
        self.assertFalse(out["tooSteep"]["ok"])
        self.assertIn("7 dB/s", out["tooSteep"]["error"])
        self.assertTrue(out["ok1Ok"])
        self.assertFalse(out["cumRefused"]["ok"])
        self.assertIn("3 dB", out["cumRefused"]["error"])
        self.assertEqual(out["callCount"], 1)

    def test_s_curve_default_shape_and_persistence(self):
        out = _run_node(self._harness("""
const pts = [{ t: 0, db: 0 }, { t: 1.0, db: 2.0 }];
const sc = HX.envelope.sCurve(pts);
const mid = sc[Math.floor(sc.length / 2)];
const quarter = sc[Math.floor(sc.length / 4)];
const track = { id: 't1', name: 'Lead' };
const clip1 = { id: 'r4', name: 'Lead 4', kind: 'audio', len: 8, lenS: 192000 };
HX.envelope.addPoint(track, clip1, { t: 2.0, db: -1.5 });
const clipReloaded = { id: 'r4', name: 'Lead 4', kind: 'audio', len: 8, lenS: 192000 };
const restored = HX.envelope.getPoints(clipReloaded);
return {
  scLen: sc.length,
  first: sc[0],
  last: sc[sc.length - 1],
  mid,
  quarter,
  restored,
};
"""))
        self.assertGreaterEqual(out["scLen"], 16)
        self.assertAlmostEqual(out["first"]["db"], 0.0, places=4)
        self.assertAlmostEqual(out["last"]["db"], 2.0, places=4)
        self.assertAlmostEqual(out["mid"]["db"], 1.0, places=1)
        # S-curve is slower than linear at the quarter point (0.25 -> < 0.5 dB)
        self.assertLess(out["quarter"]["db"], 0.45)
        self.assertEqual(len(out["restored"]), 3)
        self.assertAlmostEqual(out["restored"][1]["db"], -1.5, places=2)

    def test_original_line_survives_a_reload(self):
        env_path = json.dumps(str(ROOT / "js" / "envelope.js"))
        out = _run_node(self._harness("""
const track = { id: 't1', name: 'Lead' };
const clip = { id: 'r5', name: 'Lead 5', kind: 'audio', len: 8, lenS: 192000 };
const first = HX.envelope.addPoint(track, clip, { t: 2.0, db: 2.5 });
/* a fresh page: the script runs again and reads its copy back */
vm.runInContext(fs.readFileSync(""" + env_path + """, 'utf8'), ctx);
const again = { id: 'r5', name: 'Lead 5', kind: 'audio', len: 8, lenS: 192000 };
const drift = HX.envelope.movePoint(track, again, 1, { t: 2.0, db: 3.5 });
return { firstOk: first.ok, drift, calls: engineCalls.length };
"""))
        self.assertTrue(out["firstOk"])
        self.assertFalse(out["drift"]["ok"])
        self.assertIn("3 dB", out["drift"]["error"])
        self.assertEqual(out["calls"], 1)

    def test_handled_keys_do_not_reach_the_page_keys(self):
        env_js = (ROOT / "js" / "envelope.js").read_text(encoding="utf-8")
        i = env_js.index("cv.addEventListener('keydown'")
        block = env_js[i:env_js.index("return { bar,", i)]
        self.assertEqual(block.count("e.stopPropagation()"), 4)

    def test_engine_undo_matches_the_engine_and_puts_the_line_back(self):
        regions_js = (ROOT / "js" / "regions.js").read_text(encoding="utf-8")
        i = regions_js.index("H.regionEnvelope = {")
        block = regions_js[i:regions_js.index("};", i)]
        # the engine names the step "set region envelope" (region_set_envelope); engineUndo compares it
        self.assertIn("undo: 'set region envelope'", block)
        # session_undo / session_redo change the engine only: the page-side line must follow them
        j = regions_js.index("HX.engineUndo = async function")
        body = regions_js[j:regions_js.index("\n  };", j)]
        self.assertIn("o.param === 'regionEnvelope') HX.setLocal(o, dir === 'undo' ? o.before : o.after)", body)
        # and the Clip view redraws the line when it changes that way
        devices_js = (ROOT / "js" / "devices.js").read_text(encoding="utf-8")
        self.assertIn("op.param === 'regionEnvelope' && S.ui.bottom === 'clip'", devices_js)

    def test_static_wiring_and_no_line_comments(self):
        env_js = (ROOT / "js" / "envelope.js").read_text(encoding="utf-8")
        index_html = (ROOT / "index.html").read_text(encoding="utf-8")
        devices_js = (ROOT / "js" / "devices.js").read_text(encoding="utf-8")
        regions_js = (ROOT / "js" / "regions.js").read_text(encoding="utf-8")
        self.assertNotIn("//", env_js)
        self.assertIn('src="js/envelope.js"', index_html)
        self.assertIn("HX.envelope.mount", devices_js)
        self.assertIn("HX.envelope.draw", devices_js)
        self.assertIn("H.regionEnvelope", regions_js)
        self.assertIn("region_set_envelope", regions_js)


if __name__ == "__main__":
    unittest.main()
