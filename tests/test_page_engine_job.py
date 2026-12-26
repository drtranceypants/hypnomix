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

    def test_a_loop_moved_after_an_edit_does_not_stand_in_the_way_of_undo(self):
        """'Not undone: the engine's last step is "set auto loop range", not this edit', for the edit and all before it."""
        r = _pagejs.run(self, SETUP + """
HX.opHandlers = HX.opHandlers || {};
P.load(['regions.js']);
run(async () => {
  HX.reloadKeepingHistory = async () => {}; HX.refreshRegions = async () => {}; HX.liveEngine = null;
  const said = []; HX.toast = (t) => said.push(String(t));
  const loop = (n) => HX.mcp.call('transport_loop_location_samples', { startSample: 0, endSample: n });
  const state = () => [Object.keys(E.regions).length, E.tracks.length, HX.S.history.length, HX.S.future.length];
  const t = await HX.mcp.call('track_add_midi', { name: 'Old', instrument: 'x' });
  HX.opHandlers.testClip = { undo: 'add region', get: () => null, apply() {}, send: () => addNotes({ call: HX.mcp.call }, t.trackId) };
  await HX.commit('Clip', [{ trackId: t.trackId, param: 'testClip', key: 'k', before: null, after: 1 }]);
  await loop(48000); await loop(96000);
  const seen = [state()];
  await HX.undo(); seen.push(state());
  await HX.redo(); seen.push(state());
  const { job } = await makeJob();
  await job.finish('Remix #2', { redo: async () => {} });
  await loop(24000);
  await HX.undo(); seen.push(state());
  await HX.undo(); seen.push(state());
  out({ seen, bad: said.filter((x) => /^Not |failed/.test(x)) });
});
""")
        self.assertEqual(r["bad"], [])
        self.assertEqual(r["seen"], [[1, 1, 1, 0], [0, 1, 0, 1], [1, 1, 1, 0], [1, 1, 1, 1], [0, 1, 0, 2]])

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


AROUND = SETUP + """
const see = () => ({ history: HX.S.history.map((h) => h.label), future: HX.S.future.map((h) => h.label), steps: E.undo.length,
  tracks: E.tracks.map((t) => t.name + ':' + t.plugins.map((p) => p.name || p.uniqueId).join('+')), regions: Object.keys(E.regions).length,
  markers: Object.values(E.markers).map((m) => m.name) });
/* what the app's own server does in the engine, unseen by the page */
const server = async (fx) => {
  const t = await E.call('track_add_midi', { name: 'Drums', instrument: 'kit' });
  await E.call('midi_note_import_json_to_new_region_samples', { trackId: t.trackId, name: 'Verse', startSample: 0, endSample: 96000,
    midi: { midi_events: [{ bar: 1, b: 1, n: 36, v: 100, l: 0.5, channel: 10 }] } });
  await E.call('markers_add', { name: 'Verse', type: 'section', bar: 1, beat: 1 });
  if (fx) await E.call('plugin_add_by_unique_id', { id: fx, uniqueId: 'echo' });
};
"""


class WorkOfTheServerTests(unittest.TestCase):
    """HX.engineJob.around: what the app's server did in the engine is one Undo, and what was done before stays undoable."""

    def test_one_undo_takes_all_of_it_back_and_a_redo_does_it_again(self):
        r = _pagejs.run(self, AROUND + """
run(async () => {
  const own = await E.call('track_add_midi', { name: 'Bass', instrument: 'synth' });
  HX.S.history.push({ label: 'Fader', ops: [], undo: async () => {}, redo: async () => {} });
  const got = await HX.engineJob.around('Groove Drummer', async () => { await server(own.trackId); return { ok: 7 }; }, { tracks: [own.trackId] });
  const made = see(); await HX.undo();
  const undone = see(); await HX.redo();
  const redone = see(); await HX.undo(); await HX.undo();
  out({ got, made, undone, redone, last: see() });
});
""")
        full = ["Bass:synth+echo", "Drums:kit"]
        self.assertEqual(r["got"], {"ok": 7})
        self.assertEqual(r["made"], {"history": ["Fader", "Groove Drummer"], "future": [], "steps": 2, "tracks": full, "regions": 1, "markers": ["Verse"]})
        self.assertEqual(r["undone"], {"history": ["Fader"], "future": ["Groove Drummer"], "steps": 0, "tracks": ["Bass:synth"], "regions": 0, "markers": []})
        self.assertEqual(r["redone"], r["made"])
        self.assertEqual((r["last"]["history"], r["last"]["future"]), ([], ["Groove Drummer", "Fader"]))

    def test_work_that_failed_or_did_nothing_leaves_nothing_and_no_entry(self):
        r = _pagejs.run(self, AROUND + """
run(async () => {
  let said = '';
  await HX.engineJob.around('X', async () => { await server(); throw new Error('no kit'); }).catch((e) => { said = e.message; });
  const failed = see();
  await HX.engineJob.around('X', async () => { await server(); return { applied: false }; }, { done: (a) => a.applied });
  out({ said, failed, nothing: see() });
});
""")
        empty = {"history": [], "future": [], "steps": 0, "tracks": [], "regions": 0, "markers": []}
        self.assertEqual((r["said"], r["failed"], r["nothing"]), ("no kit", empty, empty))

    def test_redo_never_brings_the_marker_that_counts_the_steps(self):
        r = _pagejs.run(self, AROUND + """
run(async () => {
  const toasts = []; HX.toast = (m) => toasts.push(m);
  HX.allTracks = () => []; HX.refreshRegions = async () => {};
  await HX.engineJob.around('X', async () => ({}), { done: () => false });
  const redoable = E.redo.length;
  await HX.redo();
  const probe = { redoable, marks: see().markers, said: toasts.slice() };
  /* a page opened again on a song the engine still has steps of */
  E.redo.length = 0; await E.call('markers_add', { name: 'Verse', type: 'section', bar: 1, beat: 1 });
  E.undo[E.undo.length - 1].name = 'split regions';
  toasts.length = 0; await HX.undo(); await HX.redo();
  out({ probe, said: toasts, marks: see().markers });
});
""")
        self.assertEqual(r["probe"], {"redoable": 1, "marks": [], "said": ["Nothing to redo"]})
        self.assertEqual((r["said"], r["marks"]), (["Undo: Split clips", "Redo: Split clips"], ["Verse"]))


class DrumKitTracks(unittest.TestCase):
    """browser.js: a kit on a new track, or on a silent one, is loaded with the ids the engine really gives, as one Undo."""

    def test_a_kit_is_loaded_and_taken_back(self):
        r = _pagejs.run(self, AROUND + """
P.load(['browser.js']);
run(async () => {
  HX.api = { post: async (path, body) => ({ path: '/kits/house.sf2', name: 'House Kit', instrument: { uri: 'urn:fluid', name: 'fluid' }, asked: body }) };
  const toasts = []; HX.toast = (m) => toasts.push(m);
  await HX.drumKit.newTrack({ id: 'gen:kit:house' });
  const made = see(), kit = E.tracks[0] && E.tracks[0].kit;
  await HX.undo(); const undone = see();
  const t = await E.call('tracks_add', { type: 'midi', name: 'Drum' });
  const id = t.created.routes[0].id;
  await HX.drumKit.giveAndShow({ id, name: 'Drum', real: true, kind: 'midi', devices: [] });
  const given = see(), kit2 = E.tracks[0].kit; await HX.undo();
  out({ made, kit, undone, given, kit2, last: see(), toasts });
});
""")
        self.assertEqual((r["made"]["tracks"], r["made"]["history"], r["kit"]), (["House Kit:urn:fluid"], ["New drum track: House Kit"], "/kits/house.sf2"), r["toasts"])
        self.assertEqual(r["undone"]["tracks"], [])
        self.assertEqual((r["given"]["tracks"], r["given"]["history"], r["kit2"]), (["Drum:urn:fluid"], ["Drum kit on Drum"], "/kits/house.sf2"), r["toasts"])
        self.assertEqual(r["last"]["tracks"], ["Drum:"])


class GroupUndoNames(unittest.TestCase):
    """groups.js: the undo step of a new group reads as a sentence, whatever the group is called."""

    def test_no_group_group(self):
        r = _pagejs.run(self, SETUP + """
HX.h = (tag, at, ...kids) => ({ tag, value: at && at.value, kids: kids.flat(), dataset: {}, append(...x) { this.kids.push(...x); },
  querySelectorAll() { return this.kids.flatMap((k) => (k && k.kids ? k.kids : [])).filter((k) => k && k.checked); } });
document.head = { append() {}, appendChild() {} };
HX.liveEngine = { quiet: async () => ({ groups: [] }) };
P.load(['groups.js']);
run(async () => {
  const real = E.call;
  E.call = async (t, a) => (t === 'group_create' ? { group: { groupId: 'g1', name: a.name } } : t === 'groups_list' ? { groups: [] } : real(t, a));
  HX.S.session.tracks = [{ id: '1', name: 'Bass', real: true, kind: 'audio' }, { id: '2', name: 'Drums', real: true, kind: 'audio' }];
  HX.editBlocked = () => '';
  const names = [];
  for (const typed of ['Group', 'Rhythm']) {
    HX.confirm = async (title, body) => { const find = (o) => (o && o.tag === 'input.grp-name' ? o : ((o && o.kids) || []).map(find).find(Boolean)); find(body).value = typed; return true; };
    await HX.groups.create(['1', '2']);
    await new Promise((ok) => setTimeout(ok, 20));
    names.push(HX.S.history[HX.S.history.length - 1].label);
  }
  out(names);
});
""")
        self.assertEqual(r, ["Group 2 tracks", "Group 2 tracks as Rhythm"])


if __name__ == "__main__":
    unittest.main()
