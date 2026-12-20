"""On-clip Ableton-style fade-in and fade-out handles in Arrangement (js/arrange.js):
hit-testing, left/right drag clamping, live region_set_fades commit, undo/redo, and double-click reset."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var commits = [], localSets = [], infos = [], emitted = [];
var audioClip = { id: 'c1', name: 'Lead Vox', kind: 'audio', start: 0, len: 4, fadeIn: 0.5, fadeOut: 0.25 };
var midiClip = { id: 'm1', name: 'Synth', kind: 'midi', start: 0, len: 4, fadeIn: 0, fadeOut: 0 };
var track1 = { id: 't1', name: 'Vocals', kind: 'audio', clips: [audioClip] };
var track2 = { id: 't2', name: 'Keys', kind: 'midi', clips: [midiClip] };
var tracks = [track1, track2];
var docListeners = {};
var document = window.document = {
  activeElement: { tagName: 'BODY', isContentEditable: false },
  addEventListener: function (ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
  removeEventListener: function () {},
  body: { append: function () {} },
};
var HX = window.HX = {
  S: {
    session: { name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 64, tracks: tracks, returns: [], master: null, sections: [] },
    ui: { view: 'arrange', zoom: 40, scrollX: 0, clipId: 'c1', follow: true, followPaused: false },
  },
  T: { playing: false },
  h: function () { return { addEventListener: function () {}, style: {}, append: function () {}, remove: function () {} }; },
  tv: { wheel: function () { return null; }, nudgeAll: function () { return false; }, save: function () {} },
  prefs: { get: function (k, d) { return d; }, set: function () {} },
  clamp: function (v, lo, hi) { return Math.max(lo, Math.min(hi, v)); },
  css: function () { return 'monospace'; },
  on: function () {},
  onFrame: function () {},
  emit: function (ev) { emitted.push(ev); },
  info: function (m) { infos.push(m); },
  toast: function () {},
  modalOpen: function () { return false; },
  findClip: function (id) {
    for (var i = 0; i < tracks.length; i++) {
      var c = tracks[i].clips.find(function (x) { return x.id === id; });
      if (c) return { track: tracks[i], clip: c };
    }
    return null;
  },
  track: function (id) { return tracks.find(function (t) { return t.id === id; }) || null; },
  setLocal: function (op, v) {
    localSets.push({ op: op, v: v });
    var f = HX.findClip(op.key);
    if (f && op.param === 'regionFades') {
      f.clip.fadeIn = v.fin;
      f.clip.fadeOut = v.fout;
    }
  },
  commit: function (label, ops) {
    ops.forEach(function (o) { HX.setLocal(o, o.after); });
    commits.push({ label: label, ops: ops });
    return Promise.resolve();
  },
  undoLast: function () {
    var last = commits[commits.length - 1];
    if (!last) return;
    last.ops.forEach(function (o) { HX.setLocal(o, o.before); });
  },
  redoLast: function () {
    var last = commits[commits.length - 1];
    if (!last) return;
    last.ops.forEach(function (o) { HX.setLocal(o, o.after); });
  },
};
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "arrange.js").read_text(encoding="utf-8") + "\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class TestClipFadeHandles(unittest.TestCase):
    def test_wired_in_arrange_and_regions(self):
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        reg = (DAW / "js" / "regions.js").read_text(encoding="utf-8")
        for needle in ("A.fades =", "A.fades.hitTest", "A.fades.clampFadeIn", "A.fades.clampFadeOut", "A.fades.resetFade", "A.fades.formatMs"):
            self.assertIn(needle, arr)
        self.assertIn("tool: 'region_set_fades'", reg)

    def test_hit_testing_zones_and_priority(self):
        out = run_js(self, r"""
        var F = HX.arrange.fades;
        var geom = { x0: 100, x1: 260, by: 20, zoom: 40 };
        var c = { id: 'c1', kind: 'audio', start: 0, len: 4, fadeIn: 0.5, fadeOut: 0.25 };
        // inX = 100 + 20 = 120, outX = 260 - 10 = 250
        var res = {
          hitIn: F.hitTest(c, 120, 22, geom),
          hitOut: F.hitTest(c, 250, 22, geom),
          belowZone: F.hitTest(c, 120, 35, geom),
          aboveZone: F.hitTest(c, 120, 12, geom),
          middleBody: F.hitTest(c, 180, 22, geom),
          midiClip: F.hitTest(midiClip, 103, 22, geom),
          narrowClip: F.hitTest(c, 103, 22, { x0: 100, x1: 112, by: 20, zoom: 40 }),
          // when fades are close in the middle, pick the closer handle
          touchingLeft: F.hitTest({ id: 'c2', kind: 'audio', len: 4, fadeIn: 1.9, fadeOut: 1.9 }, 178, 22, geom),
          touchingRight: F.hitTest({ id: 'c2', kind: 'audio', len: 4, fadeIn: 1.9, fadeOut: 1.9 }, 182, 22, geom),
        };
        console.log(JSON.stringify(res));
        """)
        self.assertEqual(out["hitIn"], "fadeIn")
        self.assertEqual(out["hitOut"], "fadeOut")
        self.assertIsNone(out["belowZone"])
        self.assertIsNone(out["aboveZone"])
        self.assertIsNone(out["middleBody"])
        self.assertIsNone(out["midiClip"])
        self.assertIsNone(out["narrowClip"])
        self.assertEqual(out["touchingLeft"], "fadeIn")
        self.assertEqual(out["touchingRight"], "fadeOut")

    def test_left_right_drag_clamping_and_ms_format(self):
        out = run_js(self, r"""
        var F = HX.arrange.fades;
        var c = { id: 'c1', kind: 'audio', len: 4, fadeIn: 1.0, fadeOut: 1.5 };
        var res = {
          inNeg: F.clampFadeIn(-0.5, c),
          inOver: F.clampFadeIn(3.5, c),
          inMid: F.clampFadeIn(1.25, c),
          outNeg: F.clampFadeOut(-1.0, c),
          outOver: F.clampFadeOut(3.8, c),
          outMid: F.clampFadeOut(0.75, c),
          inMsOver: F.clampFadeInMs(2500, 2000, 600),
          outMsOver: F.clampFadeOutMs(2500, 2000, 800),
          b2ms: F.beatsToMs(0.5, 120),
          ms2b: F.msToBeats(250, 120),
          fmt0: F.formatMs(0),
          fmt125: F.formatMs(125.4),
        };
        console.log(JSON.stringify(res));
        """)
        self.assertEqual(out["inNeg"], 0)
        self.assertEqual(out["inOver"], 2.5)
        self.assertEqual(out["inMid"], 1.25)
        self.assertEqual(out["outNeg"], 0)
        self.assertEqual(out["outOver"], 3.0)
        self.assertEqual(out["outMid"], 0.75)
        self.assertEqual(out["inMsOver"], 1400)
        self.assertEqual(out["outMsOver"], 1200)
        self.assertAlmostEqual(out["b2ms"], 250.0)
        self.assertAlmostEqual(out["ms2b"], 0.5)
        self.assertEqual(out["fmt0"], "0 ms")
        self.assertEqual(out["fmt125"], "125 ms")

    def test_double_click_reset_commit_and_undo_redo(self):
        out = run_js(self, r"""
        var F = HX.arrange.fades;
        var okIn = F.resetFade('t1', audioClip, 'fadeIn');
        var afterResetIn = { fin: audioClip.fadeIn, fout: audioClip.fadeOut, commits: commits.length, param: commits[0].ops[0].param };
        var noopIn = F.resetFade('t1', audioClip, 'fadeIn');
        HX.undoLast();
        var afterUndo = { fin: audioClip.fadeIn, fout: audioClip.fadeOut };
        HX.redoLast();
        var afterRedo = { fin: audioClip.fadeIn, fout: audioClip.fadeOut };
        var okOut = F.resetFade('t1', audioClip, 'fadeOut');
        var afterResetOut = { fin: audioClip.fadeIn, fout: audioClip.fadeOut, commits: commits.length };
        console.log(JSON.stringify({ okIn, afterResetIn, noopIn, afterUndo, afterRedo, okOut, afterResetOut }));
        """)
        self.assertTrue(out["okIn"])
        self.assertEqual(out["afterResetIn"], {"fin": 0, "fout": 0.25, "commits": 1, "param": "regionFades"})
        self.assertFalse(out["noopIn"])
        self.assertEqual(out["afterUndo"], {"fin": 0.5, "fout": 0.25})
        self.assertEqual(out["afterRedo"], {"fin": 0, "fout": 0.25})
        self.assertTrue(out["okOut"])
        self.assertEqual(out["afterResetOut"], {"fin": 0, "fout": 0, "commits": 2})


if __name__ == "__main__":
    unittest.main()
