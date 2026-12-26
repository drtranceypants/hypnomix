"""daw/js/engine_job.js: several engine steps are ONE entry of the page's history, run in node (tests/_pagejs.py) with the
page's own store.js (history, undo, redo) against a fake engine (tests/_fakeengine.js) that refuses what the shipped engine
would not know."""
import unittest

from tests import _pagejs

SETUP = """
P.load(['util.js', 'store.js', 'engine_job.js']);
HX.S.session = { tracks: [], returns: [], master: { id: 'master' }, locators: [] };
HX.toast = () => {};
HX.reloadKeepingHistory = async () => {};
const addNotes = async (job, trackId) => job.call('midi_note_import_json_to_new_region_samples', {
  trackId, name: 'Part', startSample: 0, endSample: 96000,
  midi: { ticks_per_quarter: 960, time_signature: '4/4', channel_base: 'one',
          midi_events: [{ bar: 1, b: 1, n: 36, v: 100, l: 0.5, channel: 1 }, { bar: 2, b: 3, n: 38, v: 90, l: 0.5, channel: 1 }] } });
const makeJob = async () => {
  const job = await HX.engineJob.begin();
  const t = await job.call('track_add_midi', { name: 'Remix', instrument: 'lv2:urn:hypnomix:synth' });
  await addNotes(job, t.trackId);
  await job.call('markers_add', { name: 'Remix #2', type: 'section', bar: 1, beat: 1 });
  return { job, trackId: t.trackId };
};
"""


class EngineJobTests(unittest.TestCase):
    def test_many_steps_are_one_history_entry_and_undo_takes_all_back(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const base = E.undo.length;
  const { job, trackId } = await makeJob();
  let again = 0;
  await job.finish('Remix #2', { redo: async (j) => {
    again++;
    const t = await j.call('track_add_midi', { name: 'Remix', instrument: 'lv2:urn:hypnomix:synth' });
    await addNotes(j, t.trackId);
    await j.call('markers_add', { name: 'Remix #2', type: 'section', bar: 1, beat: 1 });
  } });
  const made = { history: HX.S.history.length, tracks: E.tracks.length, regions: Object.keys(E.regions).length,
    markers: Object.keys(E.markers).length, undoSteps: E.undo.length - base, label: HX.S.history[0].label, jobTracks: job.tracks.length, jobMarkers: job.markers.length };
  await HX.undo();
  const undone = { history: HX.S.history.length, future: HX.S.future.length, tracks: E.tracks.length, regions: Object.keys(E.regions).length,
    markers: Object.keys(E.markers).length, undoSteps: E.undo.length - base };
  await HX.redo();
  const redone = { history: HX.S.history.length, future: HX.S.future.length, tracks: E.tracks.length, regions: Object.keys(E.regions).length,
    markers: Object.keys(E.markers).length, undoSteps: E.undo.length - base, again };
  await HX.undo();
  const last = { tracks: E.tracks.length, regions: Object.keys(E.regions).length, undoSteps: E.undo.length - base };
  out({ made, undone, redone, last });
});
""")
        self.assertEqual(r["made"], {"history": 1, "tracks": 1, "regions": 1, "markers": 1, "undoSteps": 2,
                                      "label": "Remix #2", "jobTracks": 1, "jobMarkers": 1})
        self.assertEqual(r["undone"], {"history": 0, "future": 1, "tracks": 0, "regions": 0, "markers": 0, "undoSteps": 0})
        self.assertEqual(r["redone"], {"history": 1, "future": 0, "tracks": 1, "regions": 1, "markers": 1, "undoSteps": 2, "again": 1})
        self.assertEqual(r["last"], {"tracks": 0, "regions": 0, "undoSteps": 0})

    def test_a_step_that_fails_leaves_nothing_behind(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const base = E.undo.length;
  const job = await HX.engineJob.begin();
  const t = await job.call('track_add_midi', { name: 'Half', instrument: 'x' });
  await addNotes(job, t.trackId);
  let refused = '';
  try { await job.call('markers_add', { name: 'x', type: 'not-a-kind', bar: 1, beat: 1 }); } catch (e) { refused = e.message; }
  await job.drop();
  out({ refused, tracks: E.tracks.length, regions: Object.keys(E.regions).length, undoSteps: E.undo.length - base,
        history: HX.S.history.length, removed: E.callsOf('track_remove').map((c) => c.args) });
});
""")
        self.assertIn("must be one of", r["refused"])
        self.assertEqual((r["tracks"], r["regions"], r["undoSteps"], r["history"]), (0, 0, 0, 0))
        self.assertEqual(r["removed"], [{"track_id": r["removed"][0]["track_id"], "confirm": True}])

    def test_a_track_made_while_the_engine_says_no_is_removed(self):
        """track_add_midi that throws after the engine made a track (an empty one with the name): it is taken away again."""
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const job = await HX.engineJob.begin();
  const real = E.call;
  E.call = async (tool, args) => {
    const r = await real(tool, args);
    if (tool === 'track_add_midi') throw new Error('instrument not found');
    return r;
  };
  let msg = '';
  try { await job.call('track_add_midi', { name: 'Ghost', instrument: 'nope' }); } catch (e) { msg = e.message; }
  out({ msg, tracks: E.tracks.length });
});
""")
        self.assertIn("instrument not found", r["msg"])
        self.assertEqual(r["tracks"], 0)

    def test_undo_of_a_track_made_from_slices_leaves_the_edits_before_it_undoable(self):
        """The track went, its notes stayed as a step in the engine's list: 'Not undone: the engine's last step is
        "add midi region", not this edit', for every edit before it."""
        r = _pagejs.run(self, SETUP + """
HX.opHandlers = HX.opHandlers || {};
P.load(['slice_midi.js']);
run(async () => {
  HX.S.ui = HX.S.ui || {};
  await HX.mcp.call('track_add_midi', { name: 'Old', instrument: 'x' });
  const base = E.undo.length, tracks = E.tracks.length;
  const op = { trackId: '', param: 'sliceMidiTrack', key: 'slice_to_sampler', before: null, after: { id: 'x1', name: 'Slices', kind: 'midi', devices: [],
    clips: [{ id: 'c1', name: 'Slices', kind: 'midi', start: 0, len: 4, notes: [{ t: 0, len: 1, pitch: 36, vel: 100, channel: 1 }] }] } };
  const h = HX.opHandlers.sliceMidiTrack;
  await h.send(op, op.after);
  const made = { steps: E.undo.length - base, tracks: E.tracks.length - tracks };
  await h.send(op, null);
  const undone = { steps: E.undo.length - base, tracks: E.tracks.length - tracks, regions: Object.keys(E.regions).length };
  await h.send(op, op.after);
  await HX.mcp.call('markers_add', { name: 'later', type: 'mark', bar: 2, beat: 1 });     // somebody's step after it: it stays
  await h.send(op, null);
  HX.S.future = [{ label: 'import' }, { label: 'slices', ops: [{ param: 'sliceMidiTrack' }] }];
  HX.engineJob.pruneRedo();
  out({ made, undone, later: Object.keys(E.markers).length, future: HX.S.future.map((f) => f.label) });
});
""")
        self.assertEqual(r["made"]["tracks"], 1)
        self.assertGreater(r["made"]["steps"], 0)
        self.assertEqual(r["undone"], {"steps": 0, "tracks": 0, "regions": 0})
        self.assertEqual(r["later"], 1)
        self.assertEqual(r["future"], ["slices"])            # its redo makes it anew

    def test_prune_redo_keeps_only_the_jobs_next_to_the_redo(self):
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const mk = (n, anew) => ({ label: n, anew: !!anew });
  HX.S.future = [mk('old'), mk('older'), mk('j1', true), mk('j2', true)];
  HX.engineJob.pruneRedo();
  const a = HX.S.future.map((x) => x.label);
  HX.S.future = [mk('j0', true), mk('plain')];
  await HX.engineJob.begin();            // begin() prunes as well
  const b = HX.S.future.map((x) => x.label);
  out({ a, b });
});
""")
        self.assertEqual(r["a"], ["j1", "j2"])
        self.assertEqual(r["b"], [])


if __name__ == "__main__":
    unittest.main()
