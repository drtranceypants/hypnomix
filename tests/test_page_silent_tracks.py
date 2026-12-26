"""daw/js/io_routing.js: a song from an older version can hold tracks whose output goes nowhere. They are named, and one click
connects them to the Master; a track that is silent on purpose is left alone. Run in node (tests/_pagejs.py)."""
import json
import unittest

from tests import _pagejs

SETUP = """
P.load(['util.js']); HX.S = {}; P.load(['io_routing.js']);
const known = JSON.parse(require('fs').readFileSync(%s, 'utf8'));
const M = [['hypnomix:Master/audio_in 1'], ['hypnomix:Master/audio_in 2']], none = () => [[], []];
const io = { bass: none(), drums: none(), key: none(), dry: none(), rec: none(), only: none(), hw: [['system:playback_3'], ['system:playback_4']], good: M, midi: [] };
const real = (id, more) => Object.assign({ id, name: id, real: true }, more);
HX.S.session = { path: '/x', tracks: [...Object.keys(io).map((id) => real(id, id === 'only' ? { ioRouting: { audioTo: 'sends-only' } } : {})), { id: 'demo', name: 'demo' }] };
const T = {
  track_get_io: (a) => ({ inputs: a.track_id === 'rec' ? [['hypnomix:Master/audio_out 1'], []] : [['system:capture_1'], []], outputs: io[a.track_id] }),
  track_get_info: (a) => ({ sends: a.id === 'dry' || a.id === 'bass' ? [{ targetRouteId: 'ret' }] : [] }),
  plugin_get_sidechain: () => ({ sidechains: [{ trackId: 'good', sources: [{ trackId: 'key' }] }] }),
  group_list: () => ({ groups: [{ id: 1, busId: null, members: [{ trackId: 'bass' }] }, { id: 2, busId: 9, members: [{ trackId: 'dry' }] }] }),
  route_connect_output: (a) => { if (HX.broken) return; const l = io[a.route_id]; l[a.channel] = a.exclusive ? [a.port] : l[a.channel].concat(a.port); },
  route_disconnect_output: (a) => { const l = io[a.route_id]; l[a.channel] = l[a.channel].filter((p) => p !== a.port); },
};
HX.mcp = { connected: true, tools: Object.keys(known), call: async (tool, args) => {
  Object.keys(args || {}).forEach((k) => { if (!known[tool].args.includes(k)) throw new Error(tool + ' has no ' + k); });
  return JSON.parse(JSON.stringify(T[tool](args) || {}));
} };
const jobs = [];
HX.engineJob = { able: () => true, begin: async () => { let back = null; const j = { label: '', call: HX.mcp.call, takeBack: (f) => { back = f; }, drop: async () => { j.dropped = true; await back(); },
  finish: async (label, o) => { j.label = label; j.undo = back; j.redo = () => o.redo(j); } }; jobs.push(j); return j; } };
const outs = () => JSON.stringify([io.bass, io.drums]);
""" % json.dumps(_pagejs.FIXTURE.as_posix())


class SilentTracks(unittest.TestCase):
    def test_only_the_tracks_that_lost_their_output_are_named(self):
        r = _pagejs.run(self, SETUP + "run(async () => { out({ lost: (await HX.ioRouting.lostTracks()).map((t) => t.name) }); });")
        # bass has a send too, but its group lost its channel; dry (sends), key (sidechain), rec (records the Master), only, hw are routed on purpose
        self.assertEqual(r["lost"], ["bass", "drums"])

    def test_one_click_connects_them_and_one_undo_takes_it_back(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const lost = await HX.ioRouting.lostTracks(), before = outs();
  await HX.ioRouting.connectToMain(lost);
  const after = outs(), left = (await HX.ioRouting.lostTracks()).length;
  await jobs[0].undo(); const undone = outs() === before;
  await jobs[0].redo(); out({ after, left, undone, redone: outs() === after, labels: jobs.map((j) => j.label) });
});
""")
        main = [["hypnomix:Master/audio_in 1"], ["hypnomix:Master/audio_in 2"]]
        self.assertEqual(json.loads(r["after"]), [main, main])
        self.assertEqual((r["left"], r["undone"], r["redone"]), (0, True, True))
        self.assertEqual(r["labels"], ["Connect 2 tracks to the Master"])

    def test_a_connection_the_engine_did_not_make_is_said(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  HX.broken = true; let said = '';
  try { await HX.ioRouting.connectToMain(await HX.ioRouting.lostTracks()); } catch (e) { said = e.message; }
  out({ said, dropped: jobs[0].dropped, label: jobs[0].label });
});
""")
        self.assertEqual(r, {"said": "the engine did not connect it", "dropped": True, "label": ""})


if __name__ == "__main__":
    unittest.main()
