"""Send to MIDI of the Chord Track makes a track and a clip: one entry of the undo list (it took two Undo)."""
import unittest

from tests import _pagejs


class SendToMidi(unittest.TestCase):
    def test_one_undo_takes_the_track_and_the_clip_back(self):
        r = _pagejs.run(self, """
P.load(['util.js', 'store.js', 'engine_job.js', 'song_parts.js']);
const said = []; HX.toast = (m) => said.push(m);
HX.S.session = { tempo: 90, sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, meter: [4, 4], locators: [] };
HX.allTracks = () => HX.S.session.tracks;
HX.reloadKeepingHistory = async () => { HX.S.session.tracks = E.tracks.map((t) => ({ id: t.id, name: t.name, kind: t.type, clips: E.regionsOf(t.id).map((x) => ({ id: x.regionId })) })); };
const full = [{ start_beat: 0, duration_beats: 4, pitch: 60, velocity: 90 }, { start_beat: 6.5, duration_beats: 1.5, pitch: 64, velocity: 80 }];
HX.api = { inApp: true, post: async (u) => (/get$/.test(u) ? { chords: [{ id: 'a', start_beat: 0, duration_beats: 4, root: 'C', quality: 'maj' }, { id: 'b', start_beat: 4, duration_beats: 5, root: 'E', quality: 'min' }] } : { notes: full }) };
globalThis.addEventListener = () => {};
HX.S.session.dir = '/song';
P.load(['chord_track.js']);
run(async () => {
  await HX.chordTrack.reload();
  const now = () => [E.tracks.length, Object.values(E.regions).map((x) => [x.name, x.startSample, x.endSample, x.notes.map((n) => [n.beat, n.n, n.v, n.l])])];
  const ok = await HX.chordTrack.sendToMidi({});
  const made = now(), labels = HX.S.history.map((h) => h.label);
  await HX.undo(); const none = now();
  await HX.redo(); const again = now(), entries = HX.S.history.length;
  await HX.undo();
  const call = HX.mcp.call; HX.mcp.call = async (n, a) => { if (/import/.test(n)) throw new Error('no'); return call(n, a); };
  const bad = await HX.chordTrack.sendToMidi({});
  out({ ok, made, labels, none, again, entries, bad, left: now(), after: HX.S.history.length });
});
""")
        clip = ["Chord Track", 0, 12 * 32000, [[0, 60, 90, 4], [6.5, 64, 80, 1.5]]]
        self.assertEqual((r["ok"], r["made"], r["labels"]), (True, [1, [clip]], ["Send chords to MIDI"]))
        self.assertEqual(r["none"], [0, []])
        self.assertEqual((r["again"], r["entries"]), ([1, [clip]], 1))
        self.assertEqual((r["bad"], r["left"], r["after"]), (False, [0, []], 0))


if __name__ == "__main__":
    unittest.main()
