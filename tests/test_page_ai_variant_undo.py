"""A remix of a clip that is taken back (Undo) leaves nothing in the engine's own undo list: the steps of its files stayed
there, and no edit made before the remix could be undone any more. Its clip keeps its name when Redo brings it back."""
import unittest

from tests import _pagejs


class AiVariantUndo(unittest.TestCase):
    def test_the_edit_before_a_remix_can_still_be_undone_and_the_clip_keeps_its_name(self):
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'engine_job.js', 'song_parts.js']);
HX.toast = () => {}; globalThis.addEventListener = () => {}; window.__HX_AIA_NOAUTO = true;
const kept = {}; window.localStorage = { getItem: (k) => kept[k] || null, setItem: (k, v) => { kept[k] = v; } };
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, meter: [4, 4], locators: [], dir: '/song' };
HX.allTracks = () => HX.S.session.tracks;
HX.track = (id) => HX.S.session.tracks.find((t) => String(t.id) === String(id)) || null;
const clips = (id) => Object.values(E.regions).filter((x) => x.trackId === String(id));
HX.reloadKeepingHistory = async () => { HX.S.session.tracks = E.tracks.map((t) => ({ id: t.id, name: t.name, kind: 'audio', real: true, clips: clips(t.id).map((x) => ({ id: x.regionId, name: x.name })) })); };
/* a file is one step of the engine's; a name that was there before gets a number, as in the engine */
const names = new Set(), call = HX.mcp.call;
HX.mcp.call = async (n, a, o) => {
  if (n === 'track_get_regions') return { regions: clips(a.id) };
  if (n === 'region/rename') { const x = E.regions[a.region_id], was = x.name; x.name = a.name; E.redo = []; E.undo.push({ name: 'rename region', undo: () => { x.name = was; }, redo: () => { x.name = a.name; } }); return {}; }
  if (n !== 'session_import_audio') return call(n, a, o);
  const id = String(++E.next); let name = a.paths[0].split('/').pop().replace('.wav', '');
  for (let i = 1, stem = name; names.has(name); i++) name = stem + '.' + i;
  names.add(name);
  const x = { regionId: id, trackId: String(a.track_id), name };
  E.regions[id] = x; E.redo = []; E.undo.push({ name: 'insert file', undo: () => { delete E.regions[id]; }, redo: () => { E.regions[id] = x; } });
  return { imported: [{ regionId: id }] };
};
P.load(['ai_arranger.js']);
const job = (id, n) => ({ id, kind: 'remix_clip', state: 'done', created_at: 1, params: { track_name: 'Drums', start_s: 0, end_s: 4 },
  result: { variants: Array.from({ length: n }, (_, i) => ({ path: '/song/' + id + '-' + i + '.wav', name: 'Drums (remix ' + (i + 1) + ')', position_s: 0 })), dropped: [] } });
run(async () => {
  await E.call('markers_add', { name: 'an edit before it', type: 'mark', bar: 2, beat: 1 });
  const now = () => [E.undo.map((s) => s.name), E.tracks.map((t) => clips(t.id).map((x) => x.name).join())];
  const landed = await HX.aiArranger.landJob(job('a', 2)), first = now()[1];
  await HX.undo(); const undone = now();
  await HX.redo(); const again = now()[1];
  await HX.aiArranger.deleteVariant(job('a', 2), E.tracks[0].id); const one = now()[1];
  await HX.undo(); await HX.undo(); const end = now();
  out({ landed, first, undone, again, one, end });
});
""")
        two = ["Drums (remix 1)", "Drums (remix 2)"]
        self.assertEqual((r["landed"], r["first"], r["again"]), (True, two, two))
        self.assertEqual(r["undone"], [["add marker"], []])
        self.assertEqual((r["one"], r["end"]), (["Drums (remix 2)"], [["add marker"], []]))


if __name__ == "__main__":
    unittest.main()
