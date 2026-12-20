"""Unit tests for Automation Shapes & LFO / Envelope Follower Modulator (js/auto_shapes_lfo.js)."""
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
var commits = [], toasts = [];
var tr = {
  id: 't1', name: 'Synth Lead', kind: 'midi', role: 'synth', real: true, color: '#4af',
  faderDb: 0, pan: 0,
  clips: [{ id: 'c1', start: 4, length: 8 }],
  devices: [{ id: 'd1', name: 'ACE Filter', real: false, params: [{ name: 'Cutoff', index: 0 }, { name: 'Resonance', index: 1 }] }]
};
var HX = window.HX = {
  S: { session: { name: 'Demo', tempo: 120, loop: { start: 8, end: 16 }, tracks: [tr] }, ui: { clipId: 'c1' } },
  pos: function () { return 0; },
  beatsToSec: function (b) { return b * 0.5; },
  secToBeats: function (s) { return s * 2; },
  toast: function (m) { toasts.push(m); },
  auto: {
    data: {
      t1: {
        controls: [
          { control: 'gain', name: 'Fader', current: 0, min: -60, max: 6 },
          { control: 'pan_azimuth', name: 'Pan', current: 0, min: -1, max: 1 },
          { control: 'plugin:0:0', name: 'Cutoff', current: 0.5, min: 0, max: 1 }
        ],
        lanes: { gain: { points: [], state: 'play' }, pan_azimuth: { points: [], state: 'play' }, 'plugin:0:0': { points: [], state: 'play' } }
      }
    },
    rules: { isLevel: function (c) { return c === 'gain' || c === 'trim' || String(c).indexOf('send:') === 0; } },
    write: function (track, control, call, label) {
      commits.push({ trackId: track.id, control: control, call: call, label: label });
      return Promise.resolve({ ok: true });
    }
  }
};
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "auto_shapes_lfo.js").read_text(encoding="utf-8") + "\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class Wiring(unittest.TestCase):
    def test_scripts_and_hooks(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script src="(js/[^"]+)"', html)
        self.assertIn("js/auto_shapes_lfo.js", scripts)
        self.assertLess(scripts.index("js/auto_shapes_lfo.js"), scripts.index("js/automation.js"))
        self.assertLess(scripts.index("js/auto_shapes_lfo.js"), scripts.index("js/devices.js"))

        js = (DAW / "js" / "auto_shapes_lfo.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertIsNone(re.search(r"""['"<]\s*\w*\s+on[a-z]+=["']""", js))

        auto_js = (DAW / "js" / "automation.js").read_text(encoding="utf-8")
        self.assertIn("HX.autoShapes", auto_js)
        self.assertIn("auto-shape", auto_js)

        dev_js = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        self.assertIn("HX.lfo", dev_js)
        self.assertIn("lfo-add-btn", dev_js)
        self.assertIn("dev-lfo", dev_js)

        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        for sel in (".auto-shape", ".dev-lfo", ".lfo-cv", ".lfo-add-btn"):
            self.assertIn(sel, css)


class AutomationShapes(unittest.TestCase):
    def test_all_eight_shapes_generate_clean_breakpoints(self):
        r = run_js(self, r"""
var shapes = ['sine', 'triangle', 'saw_up', 'saw_down', 'square', 'ramp_up', 'ramp_down', 's_curve'];
var out = {};
shapes.forEach(function (s) {
  var pts = HX.autoShapes.generate(s, 4, 12, -1, 1, 2);
  var monotonic = true, bounded = true;
  for (var i = 0; i < pts.length; i++) {
    if (pts[i].beat < 4 - 1e-6 || pts[i].beat > 12 + 1e-6) bounded = false;
    if (pts[i].value < -1 - 1e-6 || pts[i].value > 1 + 1e-6) bounded = false;
    if (i > 0 && pts[i].beat < pts[i - 1].beat) monotonic = false;
  }
  out[s] = { count: pts.length, first: pts[0], last: pts[pts.length - 1], monotonic: monotonic, bounded: bounded };
});
out.empty = HX.autoShapes.generate('sine', 12, 4, 0, 1, 1).length;
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["empty"], 0)
        for s in ("sine", "triangle", "saw_up", "saw_down", "square", "ramp_up", "ramp_down", "s_curve"):
            info = r[s]
            self.assertGreaterEqual(info["count"], 2, s)
            self.assertTrue(info["monotonic"], s)
            self.assertTrue(info["bounded"], s)
            self.assertAlmostEqual(info["first"]["beat"], 4.0, places=3)
            self.assertAlmostEqual(info["last"]["beat"], 12.0, places=3)

    def test_insert_into_lane_commits_single_automation_write(self):
        r = run_js(self, r"""
HX.autoShapes.insertIntoLane(tr, 'pan_azimuth', 'triangle', { cycles: 2 });
console.log(JSON.stringify({ count: commits.length, commit: commits[0] }));
""")
        self.assertEqual(r["count"], 1)
        c = r["commit"]
        self.assertEqual(c["trackId"], "t1")
        self.assertEqual(c["control"], "pan_azimuth")
        self.assertEqual(c["call"]["tool"], "automation_write")
        args = c["call"]["args"]
        self.assertEqual(args["mode"], "replace-range")
        self.assertAlmostEqual(args["start"], 4.0, places=3)
        self.assertAlmostEqual(args["end"], 8.0, places=3)
        self.assertGreaterEqual(len(args["points"]), 5)


class LfoModulator(unittest.TestCase):
    def test_lfo_and_env_follower_evaluation(self):
        r = run_js(self, r"""
var mod = HX.lfo.add('t1', { shape: 'sine', rateHz: 1, syncRate: 'free', depth: 1, offset: 0.5, phase: 0 });
var v0 = HX.lfo.evaluate(mod, 0, { bpm: 120 });
var vQuarter = HX.lfo.evaluate(mod, 0.25, { bpm: 120 });
var vThreeQ = HX.lfo.evaluate(mod, 0.75, { bpm: 120 });
var syncHz = HX.lfo.syncToHz('1/4', 120);
var envMod = HX.lfo.create({ mode: 'env', depth: 1, offset: 0.5 });
var envHi = HX.lfo.evaluate(envMod, 0, { inputLevel: 1.0 });
var envLo = HX.lfo.evaluate(envMod, 0, { inputLevel: 0.0 });
var preview = HX.lfo.samplePreview(mod, 16, 0, 120);
var params = HX.lfo.mappableParams(tr);
var removed = HX.lfo.remove('t1', mod.id);
console.log(JSON.stringify({
  v0: v0, vQuarter: vQuarter, vThreeQ: vThreeQ, syncHz: syncHz,
  envHi: envHi, envLo: envLo, previewLen: preview.length,
  params: params, removed: removed, remaining: HX.lfo.forTrack('t1').length
}));
""")
        self.assertAlmostEqual(r["v0"], 0.5, places=3)
        self.assertAlmostEqual(r["vQuarter"], 1.0, places=3)
        self.assertAlmostEqual(r["vThreeQ"], 0.0, places=3)
        self.assertAlmostEqual(r["syncHz"], 2.0, places=3)
        self.assertAlmostEqual(r["envHi"], 1.0, places=3)
        self.assertAlmostEqual(r["envLo"], 0.0, places=3)
        self.assertEqual(r["previewLen"], 16)
        self.assertTrue(any(p["value"] == "plugin:0:0" for p in r["params"]))
        self.assertTrue(r["removed"])
        self.assertEqual(r["remaining"], 0)

    def test_master_track_omits_lfo_button_and_refuses_add(self):
        dev_js = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        self.assertIn("if (HX.lfo && !t.isMaster)", dev_js)
        r = run_js(self, r"""
HX.track = function (id) { return id === 'master' ? { id: 'master', isMaster: true } : tr; };
var blockedId = HX.lfo.add('master', { shape: 'sine' });
var blockedMasterFlag = (function () {
  HX.track = function (id) { return { id: id, isMaster: true }; };
  return HX.lfo.add('m_bus', { shape: 'sine' });
})();
HX.track = function () { return tr; };
var okTrack = HX.lfo.add('t1', { shape: 'sine' });
console.log(JSON.stringify({
  blockedId: blockedId,
  blockedMasterFlag: blockedMasterFlag,
  masterCount: HX.lfo.forTrack('master').length,
  trackAdded: !!(okTrack && okTrack.id)
}));
""")
        self.assertIsNone(r["blockedId"])
        self.assertIsNone(r["blockedMasterFlag"])
        self.assertEqual(r["masterCount"], 0)
        self.assertTrue(r["trackAdded"])


if __name__ == "__main__":
    unittest.main()
