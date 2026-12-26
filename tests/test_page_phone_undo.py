"""What a paired phone changed in the mixer (hypnomix/app/studio_link.py) can be taken back with Undo in the DAW: js/store.js
phoneEdits, run in node against tests/_fakeengine.js."""
import unittest

from tests import _pagejs


class PhoneUndo(unittest.TestCase):
    def test_undo_takes_back_what_the_phone_did(self):
        r = _pagejs.run(self, """
const mcp = HX.mcp; globalThis.location = { protocol: 'http:', port: '1', host: 'x' }; globalThis.addEventListener = () => {};
P.load(['util.js', 'store.js', 'mcp.js']);                // mcp.js says which tool a change is
HX.mcp = mcp;
const said = []; HX.toast = (m) => said.push(m);
const vox = { id: '1', name: 'Vocals', kind: 'audio', real: true, faderDb: -9, pan: 0, mute: false, solo: false, clips: [] };
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [vox], returns: [], master: { id: 'master' } };
HX.allTracks = () => [vox]; HX.track = (id) => (id === '1' ? vox : null);
let edits = [];
const state = () => ({ phone_edits: edits });
HX.api = { inApp: true, get: async () => state() };
const poll = () => { HX.engineState = state(); HX.phoneEdits(HX.engineState); };
const e = (n, key, before, after, t) => ({ n, id: '1', key, before, after, t });
const labels = () => HX.S.history.map((h) => h.label);
const sent = () => E.calls.filter((c) => c.tool.startsWith('track_set')).map((c) => [c.tool, c.args.db ?? c.args.value ?? c.args.position]);
run(async () => {
  await E.call('track_add_midi', { name: 'Vocals', instrument: 'x' }); E.tracks[0].id = '1';
  edits = [e(1, 'mute', false, true, 1)];
  poll();                                                 // made before this page was opened
  const start = labels();
  const now = Date.now();
  edits = [...edits, e(2, 'gain_db', -3, -5, now)]; poll();
  edits[1] = e(2, 'gain_db', -3, -9, now); poll(); poll();       // the finger goes on: still the same entry
  const drag = [labels(), HX.S.history[0].ops[0].after, sent().length];
  HX.S.history.push({ label: 'made here', ops: [], t: now + 500, undo() {}, redo() {} });
  edits = [...edits, e(3, 'mute', false, true, now + 100), e(4, 'pan', 0, 0.5, now + 900)];      // not polled yet: Undo asks first
  const order = [];
  for (let i = 0; i < 4; i++) { await HX.undo(); order.push(said[said.length - 1]); }
  const back = sent(); await HX.redo(); const again = sent().pop();
  out({ start, drag, order, back, again });
});
""")
        self.assertEqual(r["start"], [])
        self.assertEqual(r["drag"], [["Vocals gain (from the phone)"], -9, 0])
        self.assertEqual(r["order"], ["Undo: Vocals pan (from the phone)", "Undo: made here", "Undo: Vocals mute (from the phone)", "Undo: Vocals gain (from the phone)"])
        self.assertEqual(r["back"], [["track_set_pan", 0.5], ["track_set_mute", False], ["track_set_fader_db", -3]])
        self.assertEqual(r["again"], ["track_set_fader_db", -9])


if __name__ == "__main__":
    unittest.main()
