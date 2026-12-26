"""daw/js/create.js: a composed take goes into the song as engine tracks that sound, with their levels, as ONE Undo; run in node
(tests/_pagejs.py) with the page's own store, engine job, song parts and synth sounds against the fake engine."""
import unittest

from tests import _pagejs

SETUP = """
P.load(['util.js', 'store.js', 'engine_job.js', 'song_parts.js', 'synth_sounds.js']);
HX.opHandlers = HX.opHandlers || {};
P.load(['slice_midi.js', 'create.js']);
const toasts = [];
HX.toast = (t) => toasts.push(t);
HX.select = () => {};
const views = [];
HX.setView = (v) => views.push(v);
const posts = [];
let LEVELS = {};
HX.api = { inApp: true, post: async (url, body) => {
  posts.push([url, body]);
  if (url === '/api/daw/sounds/kit') return { path: '/kits/studio.sf2', name: 'Studio Kit', instrument: 'lv2:urn:test:sf2' };
  if (url === '/api/daw/parts/levels') return { ok: true, levels: Object.fromEntries(body.parts.map((p) => [p.id, { fader_db: LEVELS[p.role], words: '' }]).filter((x) => x[1].fader_db != null)) };
  if (url === '/api/daw/parts/loudness') return { ok: true, loudness: Object.fromEntries(body.tracks.map((t) => [t.id, -25])), at: [] };
  throw new Error('unexpected ' + url);
} };
const setSong = (tracks) => { HX.S.session = { tempo: 120, sampleRate: 48000, tracks, returns: [], master: { id: 'master' }, sig: [4, 4], locators: [] }; };
const TAKE = { label: 'Take A', bpm: 90, root: 'A', scale: 'Minor', bars: 2, tracks: [
  { instrument: 'drums', name: 'AI Drums', notes: [{ pitch: 36, start: 0, dur: 0.25, vel: 110 }, { pitch: 38, start: 5, dur: 0.25, vel: 100 }] },
  { instrument: 'bass', name: 'AI Bass', notes: [{ pitch: 33, start: 0, dur: 1, vel: 100 }, { pitch: 33, start: 4, dur: 1, vel: 100 }] }] };
const names = () => E.tracks.map((t) => t.name);
const faders = () => E.tracks.map((t) => t.faderDb);
const RECORDING = { id: 'rec', name: 'Guitar', kind: 'audio', faderDb: 0, clips: [{ id: 'c1', name: 'Guitar', kind: 'audio', start: 0, len: 64, path: '/audio/g.wav', real: false, sourcePath: '/audio/g.wav' }] };
"""


class ComposeTests(unittest.TestCase):
    def test_a_take_becomes_tracks_that_play_level_with_the_song_and_one_undo_takes_them_back(self):
        r = _pagejs.run(self, SETUP + """
setSong([RECORDING, { id: 'x', name: 'AI Bass', kind: 'midi', clips: [] }]);
LEVELS = { drums: -3.5, bass: 1.25 };
HX.reloadKeepingHistory = async () => {};
run(async () => {
  const n = await HX.compose.sendTake(TAKE, 8);
  const regs = Object.values(E.regions);
  const made = { n, names: names(), instruments: E.tracks.map((t) => t.instrument), faders: faders(), starts: regs.map((x) => x.startSample), ends: regs.map((x) => x.endSample),
    drums: regs[0].notes.map((x) => [x.beat, x.n, x.channel]), bass: regs[1].notes.map((x) => [x.beat, x.n, x.channel]), kit: E.callsOf('sf2_load').length,
    tempo: E.callsOf('tempo_set_points').length, history: HX.S.history.map((h) => h.label), view: views.slice(-1)[0], beside: posts.filter((p) => p[0].endsWith('/levels'))[0][1].host_mix.map((h) => h.path) };
  const asked = posts.length;
  await HX.undo();
  const undone = { names: names(), regions: Object.keys(E.regions).length, history: HX.S.history.length };
  await HX.redo();
  const redone = { names: names(), faders: faders(), regions: Object.keys(E.regions).length, measured: posts.slice(asked).filter((p) => /parts/.test(p[0])).length };
  out({ made, undone, redone });
});
""")
        m = r["made"]
        self.assertEqual(m["n"], 2)
        self.assertEqual(m["names"], ["AI Drums", "AI Bass 2"])              # a name the song has already is not used twice
        self.assertEqual(m["instruments"], ["lv2:urn:test:sf2", "lv2:urn:hypnomix:synth"])
        self.assertEqual(m["kit"], 1)
        self.assertEqual(m["faders"], [-3.5, 1.25])
        self.assertEqual((m["starts"], m["ends"]), ([8 * 24000] * 2, [16 * 24000] * 2))
        self.assertEqual(m["drums"], [[0, 36, 10], [5, 38, 10]])
        self.assertEqual(m["bass"], [[0, 33, 1], [4, 33, 1]])
        self.assertEqual(m["tempo"], 0, "a song keeps its own tempo")
        self.assertEqual(m["beside"], ["/audio/g.wav"])
        self.assertEqual((m["history"], m["view"]), (["Compose: Take A (2 tracks)"], "arrange"))
        self.assertEqual(r["undone"], {"names": [], "regions": 0, "history": 0})
        self.assertEqual(r["redone"], {"names": ["AI Drums", "AI Bass 2"], "faders": [-3.5, 1.25], "regions": 2, "measured": 0})

    def test_a_new_song_is_set_to_how_loud_such_parts_are(self):
        r = _pagejs.run(self, SETUP + """
setSong([]);
HX.reloadKeepingHistory = async () => {};
run(async () => { await HX.compose.sendTake(TAKE, 0); out({ faders: faders(), levels: posts.filter((p) => p[0].endsWith('/levels')).length }); });
""")
        self.assertEqual(r, {"faders": [5, 4], "levels": 0})                  # drums -20 LU, bass -21 LU; both were measured at -25

    def test_a_part_that_gets_no_instrument_leaves_nothing_behind(self):
        r = _pagejs.run(self, SETUP + """
setSong([RECORDING]);
HX.reloadKeepingHistory = async () => {};
const real = HX.mcp.call;
let n = 0;
HX.mcp.call = (tool, args) => (tool === 'track_add_midi' && ++n === 2 ? Promise.reject(new Error('no room')) : real(tool, args));
run(async () => { const got = await HX.compose.sendTake(TAKE, 0); out({ got, names: names(), regions: Object.keys(E.regions).length, history: HX.S.history.length, said: toasts[toasts.length - 1] }); });
""")
        self.assertEqual((r["got"], r["names"], r["regions"], r["history"]), (0, [], 0, 0))
        self.assertIn("Could not add the tracks", r["said"])


if __name__ == "__main__":
    unittest.main()
