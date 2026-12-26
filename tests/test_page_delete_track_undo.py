"""Undo after a track was deleted. The clip edits of a deleted track stay in the engine's own undo list, on top of the edits
made before them: "Undo: move Bass" took such a step back and left the Bass where it was."""
import unittest

from tests import _pagejs


class DeleteTrackUndo(unittest.TestCase):
    def test_undo_goes_past_the_steps_of_a_deleted_track_and_two_deletes_wait_for_each_other(self):
        r = _pagejs.run(self, """
const mcp = HX.mcp; globalThis.location = { protocol: 'http:', port: '1', host: 'x' }; globalThis.addEventListener = () => {};
P.load(['util.js', 'store.js', 'mcp.js', 'engine_job.js', 'song_parts.js']);
HX.mcp = mcp;                                                // mcp.js was there to say which tool a change is
const said = []; HX.toast = (m) => said.push(m);
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: { id: 'master', isMaster: true }, meter: [4, 4], locators: [] };
HX.T = {};
P.load(['live.js', 'regions.js']);
HX.confirm = async () => true; HX.reloadKeepingHistory = async () => {};
const at = {}, call = HX.mcp.call;
let busy = 0, most = 0;
HX.mcp.call = async (n, a, o) => {
  if (n === 'track_remove') { busy++; most = Math.max(most, busy); await new Promise((ok) => setTimeout(ok, 5)); busy--; }
  if (n !== 'region_move_to_sample') return call(n, a, o);
  const was = at[a.regionId], now = a.sample; at[a.regionId] = now; E.redo = [];
  E.undo.push({ name: 'move region', undo: () => { at[a.regionId] = was; }, redo: () => { at[a.regionId] = now; } });
  return {};
};
run(async () => {
  const ids = [];
  for (const name of ['Bass', 'Keys', 'Vocal', 'Pad']) { const m = await E.call('tracks_add', { type: 'audio', name, count: 1 }); ids.push(m.created.routes[0].id); }
  HX.S.session.tracks = ids.map((id, i) => ({ id, name: ['Bass', 'Keys', 'Vocal', 'Pad'][i], kind: 'audio', real: true, mute: false, devices: [], sends: [], faderDb: 0,
    clips: [{ id: 'c' + i, name: 'c' + i, kind: 'audio', real: true, start: 0, len: 4, pos: 0, lenS: 96000 }] }));
  ids.forEach((id, i) => { at['c' + i] = 0; });
  HX.refreshRegions = async () => {};
  const move = (i, from, to) => HX.commit('move ' + i, [{ trackId: ids[i], param: 'regionMove', key: 'c' + i, before: { trackId: ids[i], start: from }, after: { trackId: ids[i], start: to } }]);
  const mute = () => HX.commit('mute', [{ trackId: ids[1], param: 'mute', before: false, after: true }]);
  await move(0, 0, 4); await move(2, 0, 4); await mute(); await move(2, 4, 8); await move(1, 0, 4); await move(3, 0, 4);
  const [, , vocal, pad] = HX.S.session.tracks;
  await Promise.all([HX.deleteTrack(vocal), HX.deleteTrack(pad)]);
  const labels = HX.S.history.map((h) => h.label), seen = [];
  const now = () => [at.c0, at.c1, HX.track(ids[1]).mute];
  for (let i = 0; i < 3; i++) { await HX.undo(); seen.push(now()); }
  for (let i = 0; i < 3; i++) { await HX.redo(); seen.push(now()); }
  out({ labels, seen, most, said, left: E.undo.length });
});
""")
        self.assertEqual(r["labels"], ["move 0", "mute", "move 1"], r)
        beat = 24000
        self.assertEqual(r["seen"], [[4 * beat, 0, True], [4 * beat, 0, False], [0, 0, False],
                                     [4 * beat, 0, False], [4 * beat, 0, True], [4 * beat, 4 * beat, True]], r)
        self.assertEqual((r["most"], r["left"]), (1, 5), r)


if __name__ == "__main__":
    unittest.main()
