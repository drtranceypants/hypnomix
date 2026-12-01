"""Unit tests for Ableton Live 12 style Clip Envelopes / Per-Clip Modulation (js/clip_envelopes.js)."""
import json
from pathlib import Path
import unittest

from tests.test_daw_keys import run_js

DAW_DIR = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw"
CLIP_ENV_JS = (DAW_DIR / "js" / "clip_envelopes.js").read_text(encoding="utf-8")
INDEX_HTML = (DAW_DIR / "index.html").read_text(encoding="utf-8")
DEVICES_JS = (DAW_DIR / "js" / "devices.js").read_text(encoding="utf-8")


def _run_clip_env(case, body: str):
    preamble = r"""
var listeners = {};
var HX = window.HX = {
  S: {
    session: { tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: null },
    history: [],
    future: [],
    ui: { trackId: 't1', clipId: 'c1', bottom: 'clip' },
  },
  opHandlers: {},
  mcp: { connected: false, calls: [], hasTool: function () { return true; }, call: function (tool, args) { this.calls.push({ tool: tool, args: args }); return Promise.resolve({ ok: true }); } },
  on: function (ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
  emit: function (ev, data) { (listeners[ev] || []).forEach(function (fn) { fn(data); }); },
  log: function () {},
  dbToGain: function (db) { return Math.pow(10, db / 20); },
  beatsToSec: function (b) { return (b * 60) / HX.S.session.tempo; },
  findClip: function (id) {
    for (var i = 0; i < HX.S.session.tracks.length; i++) {
      var t = HX.S.session.tracks[i];
      for (var j = 0; j < t.clips.length; j++) {
        if (t.clips[j].id === id) return { track: t, clip: t.clips[j] };
      }
    }
    return null;
  },
  commit: function (label, ops) {
    ops.forEach(function (o) {
      var hd = HX.opHandlers[o.param];
      if (hd && hd.apply) hd.apply(o, o.after);
      if (hd && hd.send) hd.send(o, o.after);
    });
    HX.S.history.push({ label: label, ops: ops });
    HX.S.future = [];
    return Promise.resolve();
  },
  undo: function () {
    var entry = HX.S.history.pop();
    if (!entry) return;
    entry.ops.forEach(function (o) {
      var hd = HX.opHandlers[o.param];
      if (hd && hd.apply) hd.apply(o, o.before);
      if (hd && hd.send) hd.send(o, o.before);
    });
    HX.S.future.push(entry);
  },
  redo: function () {
    var entry = HX.S.future.pop();
    if (!entry) return;
    entry.ops.forEach(function (o) {
      var hd = HX.opHandlers[o.param];
      if (hd && hd.apply) hd.apply(o, o.after);
      if (hd && hd.send) hd.send(o, o.after);
    });
    HX.S.history.push(entry);
  },
};
"""
    return run_js(case, preamble + "\n" + CLIP_ENV_JS + "\n" + body, [])


class ClipEnvelopesWiringTests(unittest.TestCase):
    def test_script_loaded_in_index_and_mounted_in_devices(self):
        self.assertIn('<script src="js/clip_envelopes.js"></script>', INDEX_HTML)
        self.assertIn("HX.clipEnv.mount(envPane, t, c)", DEVICES_JS)
        self.assertIn("op.param === 'clipEnvelope'", DEVICES_JS)


class ClipEnvelopesLogicTests(unittest.TestCase):
    def test_targets_include_builtins_and_device_params(self):
        res = _run_clip_env(self, r"""
var track = {
  id: 't1',
  devices: [
    { name: 'Filter', params: [{ n: 'Cutoff', min: 20, max: 20000, v: 1000, unit: 'Hz' }, { n: 'Res', min: 0, max: 1, v: 0.2 }] }
  ],
  clips: [{ id: 'c1', name: 'Loop', len: 8 }]
};
var targets = HX.clipEnv.targetsFor(track, track.clips[0]);
print(JSON.stringify(targets.map(function (t) { return t.id; })));
""")
        self.assertEqual(res, ["gain", "pan", "transpose", "dev:0:0", "dev:0:1"])

    def test_breakpoints_add_move_delete_clear(self):
        res = _run_clip_env(self, r"""
var clip = { id: 'c1', len: 8 };
var spec = HX.clipEnv.targetSpec(null, clip, 'gain');
var env = HX.clipEnv.ensure(clip, 'gain');
env = HX.clipEnv.addPoint(env, 4, -6, spec, clip);
env = HX.clipEnv.addPoint(env, 1, 6, spec, clip);
env = HX.clipEnv.addPoint(env, 99, 50, spec, clip); // clamps beat->8, value->12
var afterAdd = env.points.slice();
env = HX.clipEnv.movePoint(env, 0, 2, 3, spec, clip);
var afterMove = env.points.slice();
env = HX.clipEnv.deletePoint(env, 1);
var afterDel = env.points.slice();
env = HX.clipEnv.clear(env);
print(JSON.stringify({ afterAdd: afterAdd, afterMove: afterMove, afterDel: afterDel, afterClear: env.points }));
""")
        self.assertEqual(res["afterAdd"], [
            {"beat": 1, "value": 6},
            {"beat": 4, "value": -6},
            {"beat": 8, "value": 12},
        ])
        self.assertEqual(res["afterMove"], [
            {"beat": 2, "value": 3},
            {"beat": 4, "value": -6},
            {"beat": 8, "value": 12},
        ])
        self.assertEqual(res["afterDel"], [
            {"beat": 2, "value": 3},
            {"beat": 8, "value": 12},
        ])
        self.assertEqual(res["afterClear"], [])

    def test_eval_at_linked_and_unlinked_wrapping(self):
        res = _run_clip_env(self, r"""
var clip = { id: 'c1', len: 8 };
var linkedEnv = { linked: true, lengthBeats: 8, points: [{ beat: 0, value: 0 }, { beat: 4, value: 10 }] };
var unlinkedEnv = HX.clipEnv.setLengthBeats(HX.clipEnv.setLinked(linkedEnv, false, clip), 3);
unlinkedEnv.points = [{ beat: 0, value: 0 }, { beat: 3, value: 6 }];
print(JSON.stringify({
  linked0: HX.clipEnv.evalAt(linkedEnv, 0),
  linked2: HX.clipEnv.evalAt(linkedEnv, 2),
  linked6: HX.clipEnv.evalAt(linkedEnv, 6),
  unlinked1_5: HX.clipEnv.evalAt(unlinkedEnv, 1.5),
  unlinked4_5: HX.clipEnv.evalAt(unlinkedEnv, 4.5),   // wraps 4.5 % 3 = 1.5 -> 3
  unlinkedNeg: HX.clipEnv.evalAt(unlinkedEnv, -1.5),  // wraps -1.5 mod 3 = 1.5 -> 3
  emptyDef: HX.clipEnv.evalAt({ linked: true, lengthBeats: 4, points: [] }, 2, -3),
}));
""")
        self.assertAlmostEqual(res["linked0"], 0.0)
        self.assertAlmostEqual(res["linked2"], 5.0)
        self.assertAlmostEqual(res["linked6"], 10.0)
        self.assertAlmostEqual(res["unlinked1_5"], 3.0)
        self.assertAlmostEqual(res["unlinked4_5"], 3.0)
        self.assertAlmostEqual(res["unlinkedNeg"], 3.0)
        self.assertAlmostEqual(res["emptyDef"], -3.0)

    def test_commit_undo_redo_and_engine_gain_sync(self):
        res = _run_clip_env(self, r"""
var clip = { id: 'r1', name: 'Vox', len: 4, real: true };
var track = { id: 't1', clips: [clip], devices: [] };
HX.S.session.tracks = [track];
HX.mcp.connected = true;

var spec = HX.clipEnv.targetSpec(track, clip, 'gain');
var env1 = HX.clipEnv.addPoint(HX.clipEnv.ensure(clip, 'gain'), 0, 0, spec, clip);
env1 = HX.clipEnv.addPoint(env1, 2, -6, spec, clip);
HX.clipEnv.commit(track, clip, 'gain', env1, 'Edit gain env');

var panEnv = HX.clipEnv.addPoint(HX.clipEnv.ensure(clip, 'pan'), 1, 0.5, HX.clipEnv.targetSpec(track, clip, 'pan'), clip);
HX.clipEnv.commit(track, clip, 'pan', panEnv, 'Edit pan env');

var historyLen = HX.S.history.length;
var callsAfterCommit = HX.mcp.calls.slice();

HX.undo(); // undoes pan
var panAfterUndo = clip.envelopes.pan || null;
HX.undo(); // undoes gain
var gainAfterUndo = clip.envelopes.gain || null;
HX.redo(); // redoes gain
var gainAfterRedo = clip.envelopes.gain || null;

print(JSON.stringify({
  historyLen: historyLen,
  callsAfterCommit: callsAfterCommit,
  panAfterUndo: panAfterUndo,
  gainAfterUndo: gainAfterUndo,
  gainAfterRedo: gainAfterRedo,
}));
""")
        self.assertEqual(res["historyLen"], 2)
        # Only gain should have called region_set_envelope (pan must not)
        self.assertEqual(len(res["callsAfterCommit"]), 1)
        self.assertEqual(res["callsAfterCommit"][0]["tool"], "region_set_envelope")
        self.assertEqual(res["callsAfterCommit"][0]["args"]["region_id"], "r1")
        pts = res["callsAfterCommit"][0]["args"]["points"]
        self.assertEqual(len(pts), 2)
        self.assertEqual(pts[0][0], 0)
        self.assertAlmostEqual(pts[0][1], 1.0, places=4)
        self.assertEqual(pts[1][0], 48000)  # 2 beats at 120 BPM = 1.0 sec = 48000 samples
        self.assertAlmostEqual(pts[1][1], 0.501187, places=4)
        # Undo/redo state
        self.assertEqual(res["panAfterUndo"]["points"], [])
        self.assertEqual(res["gainAfterUndo"]["points"], [])
        self.assertEqual(len(res["gainAfterRedo"]["points"]), 2)


if __name__ == "__main__":
    unittest.main()
