"""A song saved with Dubstep Mode or Genre FX on opens with the effect playing: the panel shows it as on, with the settings it has."""
import json
import unittest

from tests import _pagejs


class DjEffectsAreShownAsTheSongHasThem(unittest.TestCase):
    def adopt(self, script, plugin, values, more, setup=""):
        body = """
const VALUES = %s, calls = [];
window.addEventListener = window.addEventListener || (() => {}); HX.on = HX.on || (() => {}); HX.S = HX.S || {}; HX.S.ui = { view: 'dj' };
HX.S.session = { name: 'Song', tempo: 120, tracks: [{ id: '1', name: 'Vocal', devices: [] }, { id: '2', name: 'Bass', devices: [{ name: %s }] }], master: { id: 'm', name: 'Master', isMaster: true } };
HX.mcp = { connected: true, call: async (name, a) => { calls.push([name, a.id, a.enabled]);
  if (name === 'track_get_info') return { plugins: a.id === '2' ? [{ index: 1, name: %s, active: true }] : [] };
  if (name === 'plugin_get_description') return { parameters: VALUES.map((v, index) => ({ index, currentValue: v, isInput: true })) };
  return {}; } };
%s
run(async () => { P.load([%s]); %s });
""" % (json.dumps(values), json.dumps(plugin), json.dumps(plugin), setup, json.dumps(script), more)
        return _pagejs.run(self, body)

    def test_dubstep_reads_back_what_it_wrote(self):
        r = self.adopt("dubstep.js", "HypnoMix Dubstep", [], """
  const D = HX.dubstep, wrong = [];
  D.presets.forEach((p) => {
    const c = Object.assign({}, D.state, p.cfg), v = D.portsFromCfg(c, 120, 2);
    if (JSON.stringify(D.portsFromCfg(D.cfgFromPorts(v, true), 120, 2)) !== JSON.stringify(v)) wrong.push(p.id);
  });
  const p = D.presets[D.presets.length - 3], v = D.portsFromCfg(Object.assign({}, D.state, p.cfg, { wobble: 0.41 }), 120, 0);
  v.forEach((x) => VALUES.push(x));
  await D.adoptFromSong();
  const st = D.state, seen = { on: st.enabled, linked: st.connected, wobble: st.wobble, bus: st.bus, preset: st.preset === p.id };
  const wrote = calls.filter((c) => /set|add|remove/.test(c[0])).length;
  calls.length = 0;
  await D.setEnabled(false);
  out({ n: D.presets.length, wrong, seen, wrote, off: calls.filter((c) => c[0] === 'plugin_set_enabled') });""")
        self.assertGreater(r["n"], 40)
        self.assertEqual(r["wrong"], [])
        self.assertEqual(r["seen"], {"on": True, "linked": True, "wobble": 0.41, "bus": "bass", "preset": True})
        self.assertEqual(r["wrote"], 0)                       # looking at it changes nothing in the song
        self.assertEqual(r["off"], [["plugin_set_enabled", "2", False]])

    def test_genre_fx(self):
        values = [1, 2, 0.33, 3, 0.2, 0.7, 0.9, 0, 90, 120] + [0.1] * 12 + [-2, 4, 5, 6]
        r = self.adopt("genres.js", "HypnoMix Genre FX", values, """
  const G = HX.genres;
  G.state.genreId = 'b';
  await G.adoptFromSong();
  const s = G.state, wrote = calls.filter((c) => /set|add|remove/.test(c[0])).length;
  out([s.enabled, s.connected, s.intensity, s.programs.b, s.phraseIdx, s.keepLows, s.splitHz, s.ceiling, s.trim3, s.counters.snapHome, s.bus, wrote]);""",
                       setup="HX.GENRE_DATA = [{ id: 'a', programs: [] }, { id: 'b', programs: [] }];")
        self.assertEqual(r, [True, True, 0.33, 2, 3, False, 90, -2, 0.1, 6, "bass", 0])


if __name__ == "__main__":
    unittest.main()
