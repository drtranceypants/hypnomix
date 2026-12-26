"""daw/js/step_sequencer.js printToMidiClip against the fake engine of tests/_fakeengine.js (run in node by tests/_pagejs.py):
the pattern becomes ONE new MIDI region at the bar the playhead is in, written as note edits the engine's own tool accepts,
a second click while the first is
still on its way prints nothing more, and a beat goes onto a drum track (a new one when there is none), as one Undo."""
import unittest

from tests import _pagejs


class PrintToMidiClipTests(unittest.TestCase):
    def test_the_pattern_is_one_region_at_the_playhead_with_every_step_as_a_note(self):
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'step_sequencer.js']);
HX.toast = () => {};
const midi = { id: 'm1', name: 'Keys', kind: 'midi', clips: [] };
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [midi], returns: [], master: { id: 'master' }, meter: [4, 4] };
HX.allTracks = () => [midi];
run(async () => {
  const t = (await E.call('track_add_midi', { name: 'Keys', instrument: 'x' })).trackId;
  midi.id = t;
  HX.S.ui.trackId = t;
  HX.pos = () => 8.7;                                     // the playhead stands in the third bar
  const SQ = HX.stepSequencer;
  const want = SQ.buildMidiNotes();
  const [a, b] = await Promise.all([SQ.printToMidiClip(), SQ.printToMidiClip()]);
  const reg = E.callsOf('midi_region_add_samples').map((c) => c.args);
  const edit = E.callsOf('midi_note_edit').map((c) => c.args);
  out({ a, b, want: want.length, reg, editCount: edit.length, edits: edit[0] && edit[0].edits.length, regionId: edit[0] && edit[0].regionId,
        real: Object.keys(E.regions), starts: edit[0].edits.map((e) => e.startBeats), notes: edit[0].edits.map((e) => e.note), pitches: want.map((n) => n.pitch) });
});
""")
        self.assertGreater(r["want"], 0)
        self.assertTrue(r["a"]["ok"] ^ r["b"]["ok"], "one of two clicks prints, the other is told it is busy")
        self.assertEqual((r["b"] if r["a"]["ok"] else r["a"]).get("reason"), "busy")
        self.assertEqual(r["reg"], [{"trackId": r["reg"][0]["trackId"], "startSample": 8 * 24000, "endSample": 8 * 24000 + 4 * 24000, "name": "Step Pattern (House)"}])
        self.assertEqual(r["editCount"], 1)
        self.assertEqual(r["edits"], r["want"])
        self.assertEqual(r["regionId"], r["real"][0])
        self.assertTrue(all(0 <= s < 4 for s in r["starts"]))
        self.assertEqual(sorted(r["notes"]), sorted(r["pitches"]))

    def test_without_a_drum_track_it_makes_one_that_sounds_and_one_undo_takes_all_of_it_back(self):
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'engine_job.js']);
HX.opHandlers = HX.opHandlers || {};
P.load(['slice_midi.js', 'step_sequencer.js']);
HX.toast = () => {};
HX.classifyTrackRole = (t) => (/drum/i.test(t.name) ? 'drums' : 'other');
HX.api = { inApp: true, post: async (url) => { if (url === '/api/daw/sounds/kit') return { path: '/kits/studio.sf2', name: 'Studio Kit', instrument: 'lv2:urn:test:sf2' }; throw new Error('unexpected ' + url); } };
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, meter: [4, 4], locators: [] };
HX.allTracks = () => HX.S.session.tracks;
HX.reloadKeepingHistory = async () => { HX.S.session.tracks = E.tracks.map((t) => ({ id: t.id, name: t.name, kind: t.type, clips: E.regionsOf(t.id).map((x) => ({ id: x.regionId })) })); };
HX.pos = () => 0;
run(async () => {
  const keys = (await E.call('track_add_midi', { name: 'Keys', instrument: 'x' })).trackId;
  await HX.reloadKeepingHistory();
  HX.S.ui.trackId = 'none';                               // an audio track, or nothing, is selected
  const names = () => E.tracks.map((t) => t.name), clips = () => Object.values(E.regions).map((x) => x.trackId);
  const a = await HX.stepSequencer.printToMidiClip();
  const drums = E.tracks[1];
  const first = { ok: a.ok, names: names(), on: clips().every((id) => id === drums.id), sf2: E.callsOf('sf2_load').length,
    channels: Array.from(new Set(E.callsOf('midi_note_edit')[0].args.edits.map((e) => e.channel))), labels: HX.S.history.map((h) => h.label) };
  await HX.stepSequencer.printToMidiClip();               // the next one goes onto the same drums
  const second = { names: names(), clips: clips().length, history: HX.S.history.length };
  await HX.undo();
  const one = { names: names(), clips: clips().length };
  await HX.undo();
  const none = { names: names(), clips: clips().length, keys: E.tracks[0].id === keys };
  await HX.redo(); await HX.redo();
  const again = { names: names(), clips: clips().length, together: new Set(clips()).size, history: HX.S.history.length };
  out({ first, second, one, none, again });
});
""")
        self.assertEqual(r["first"], {"ok": True, "names": ["Keys", "Step Drums"], "on": True, "sf2": 1, "channels": [10], "labels": ["Print step pattern"]})
        self.assertEqual(r["second"], {"names": ["Keys", "Step Drums"], "clips": 2, "history": 2})
        self.assertEqual(r["one"], {"names": ["Keys", "Step Drums"], "clips": 1})
        self.assertEqual(r["none"], {"names": ["Keys"], "clips": 0, "keys": True})
        self.assertEqual(r["again"], {"names": ["Keys", "Step Drums"], "clips": 2, "together": 1, "history": 2})

    def test_it_is_never_printed_over_a_clip_that_is_already_there(self):
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'engine_job.js']);
HX.opHandlers = HX.opHandlers || {};
P.load(['slice_midi.js', 'step_sequencer.js']);
const said = []; HX.toast = (m) => said.push(m);
HX.classifyTrackRole = (t) => (/drum/i.test(t.name) ? 'drums' : 'other');
HX.api = { inApp: true, post: async () => ({ path: '/kits/studio.sf2', name: 'Studio Kit', instrument: 'lv2:urn:test:sf2' }) };
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, meter: [4, 4], locators: [] };
HX.allTracks = () => HX.S.session.tracks;
const beat = (x) => x / 24000;
HX.reloadKeepingHistory = async () => { HX.S.session.tracks = E.tracks.map((t) => ({ id: t.id, name: t.name, kind: 'midi',
  clips: E.regionsOf(t.id).map((x) => ({ id: x.regionId, start: beat(x.startSample), len: beat(x.endSample - x.startSample) })) })); };
let at = 8; HX.pos = () => at;
run(async () => {
  const drums = (await E.call('track_add_midi', { name: 'Drums', instrument: 'x' })).trackId;
  await E.call('midi_region_add_samples', { trackId: drums, name: 'mine', startSample: 0, endSample: 10 * 24000 });
  await HX.reloadKeepingHistory();
  HX.S.ui.trackId = drums;
  const where = () => E.tracks.map((t) => [t.name, E.regionsOf(t.id).map((x) => beat(x.startSample))]);
  const steps = [];
  const go = async (b) => { at = b; await HX.stepSequencer.printToMidiClip(); steps.push([where(), said[said.length - 1].replace(/^Printed \\d+ notes to /, '')]); };
  await go(8);                                            // the clip ends in the middle of these bars
  await go(12);                                           // free bars: onto the track that is selected
  await go(12);                                           // taken by now, but the first new track is free there
  await HX.undo(); await HX.undo(); await HX.undo();
  steps.push(where());
  await HX.redo();
  steps.push(where());
  const has = HX.mcp.has; HX.mcp.has = (n) => n !== 'track_add_midi' && has(n);
  at = 4; await HX.stepSequencer.printToMidiClip();
  out({ steps, last: said[said.length - 1], after: where() });
});
""")
        why = ", because Drums already has a clip there"
        self.assertEqual(r["steps"][0], [[["Drums", [0]], ["Step Drums", [8]]], "Step Drums" + why])
        self.assertEqual(r["steps"][1], [[["Drums", [0, 12]], ["Step Drums", [8]]], "Drums"])
        self.assertEqual(r["steps"][2], [[["Drums", [0, 12]], ["Step Drums", [8, 12]]], "Step Drums" + why])
        self.assertEqual(r["steps"][3], [["Drums", [0]]])
        self.assertEqual(r["steps"][4], [["Drums", [0]], ["Step Drums", [8]]])
        self.assertEqual(r["after"], [["Drums", [0, 10]], ["Step Drums", [8]]])                # no new track possible: behind the clip
        self.assertTrue(r["last"].endswith(" notes to Drums, after the clip that is already there"), r["last"])


if __name__ == "__main__":
    unittest.main()
