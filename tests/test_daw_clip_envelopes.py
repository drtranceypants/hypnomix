"""Unit tests for Ableton Live 12 style Clip Envelopes / Per-Clip Modulation (js/clip_envelopes.js)."""
import json
from pathlib import Path
import unittest

from tests import _pagejs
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

    def test_a_real_clip_writes_only_the_gain_and_it_is_the_line_over_the_waveform(self):
        r = _pagejs.run(self, r"""
P.load(['util.js', 'store.js', 'regions.js', 'envelope.js', 'clip_envelopes.js']);
run(async () => {
  const sent = [];
  HX.mcp.connected = true; HX.mcp.has = (n) => n !== 'region_set_clip_envelope';
  HX.mcp.call = async (tool, args) => { sent.push({ tool, args }); return {}; };
  const clip = { id: 'r1', name: 'Vox', kind: 'audio', start: 0, len: 4, real: true }, track = { id: 't1', real: true, clips: [clip], devices: [] };
  HX.S.session = Object.assign(HX.S.session || {}, { name: 'Song', tempo: 120, sampleRate: 48000, tracks: [track], returns: [], master: null });
  HX.commit = async (label, ops) => { for (const o of ops) { HX.opHandlers[o.param].apply(o, o.after); if (o.param === 'regionEnvelope') { const c = HX.opHandlers.regionEnvelope.call(o, o.after); await HX.mcp.call(c.tool, c.args); } else await HX.opHandlers[o.param].send(o, o.after); } HX._last = ops; };
  const CE = HX.clipEnv, at = (pts, s) => { let i = pts.findIndex((p) => p[0] >= s); if (i <= 0) i = 1; const a = pts[i - 1], b = pts[i]; return 20 * Math.log10(a[1] + (b[1] - a[1]) * (s - a[0]) / (b[0] - a[0])); };
  const line = (shape) => ({ linked: true, lengthBeats: 4, shape, points: [{ beat: 0, value: 0 }, { beat: 4, value: -24 }] });
  await CE.commit(track, clip, 'gain', line('linear')); const lin = sent.pop();
  await CE.commit(track, clip, 'gain', line('s_curve')); const sc = sent.pop();
  const undoSteps = HX._last.filter((o) => HX.engineUndoOp(o)).length;
  const wave = HX.envelope.getPoints(clip);
  /* a line drawn over the waveform is what the Env tab shows */
  HX.envelope.commitEnvelope(track, clip, wave, [{ t: 0, db: -6 }, { t: 2, db: -12 }], 'linear'); sent.length = 0;
  const seen = CE.get(clip, 'gain');
  /* a loop of its own: two rounds of two beats, each starting at its first point */
  await CE.commit(track, clip, 'gain', { linked: false, lengthBeats: 2, shape: 'linear', points: [{ beat: 0, value: -12 }, { beat: 2, value: 0 }] });
  const loop = sent.pop();
  const db = (c, sec) => at(c.args.points, sec * 48000);
  /* an old pitch or pan line sends nothing: neither an average nor a pan at the wrong place */
  sent.length = 0;
  await CE.commit(track, clip, 'transpose', line('linear')); await CE.commit(track, clip, 'pan', line('linear'));
  out({ tool: lin.tool, lin: [0.5, 1, 1.5].map((s) => db(lin, s)), sc: [0.5, 1, 1.5].map((s) => db(sc, s)), undoSteps, wave, seen: seen.points, seenShape: seen.shape,
    loop: [0.5, 0.9, 1.5].map((s) => db(loop, s)), other: sent.length, midi: CE.uiTargetsFor(track, { id: 'm', kind: 'midi', real: true, len: 4 }).length });
});
""")
        self.assertEqual(r["tool"], "region_set_envelope")
        for got, want in zip(r["lin"], [-6, -12, -18]):
            self.assertAlmostEqual(got, want, delta=0.1)          # straight in dB, as drawn
        for got, want in zip(r["sc"], [-3.51, -12, -20.49]):
            self.assertAlmostEqual(got, want, delta=0.1)
        self.assertEqual(r["undoSteps"], 1)
        self.assertEqual([p["db"] for p in r["wave"]], [0, -24])
        self.assertEqual(r["seen"], [{"beat": 0, "value": -6}, {"beat": 4, "value": -12}])
        self.assertEqual(r["seenShape"], "linear")
        for got, want in zip(r["loop"], [-6, -1.2, -6]):
            self.assertAlmostEqual(got, want, delta=0.2)
        self.assertEqual(r["other"], 0)
        self.assertEqual(r["midi"], 0)


if __name__ == "__main__":
    unittest.main()
