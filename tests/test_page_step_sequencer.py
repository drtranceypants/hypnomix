"""daw/js/step_sequencer.js printToMidiClip against the fake engine of tests/_fakeengine.js (run in node by tests/_pagejs.py):
the pattern becomes ONE new MIDI region at the bar the playhead is in, written as note edits the engine's own tool accepts,
and a second click while the first is still on its way prints nothing more."""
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


if __name__ == "__main__":
    unittest.main()
