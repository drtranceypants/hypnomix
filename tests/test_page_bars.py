"""Places in a song that are told in bars follow the song's own bars: its tempo changes, its meter and its meter changes.
The song here is 120 BPM in 4/4 for two bars and 60 BPM in 3/4 from bar 3 on; a view beat is a beat of the first tempo."""
import unittest

from tests import _pagejs

SETUP = r"""
globalThis.window = globalThis.window || globalThis;
HX.S = Object.assign(HX.S || {}, { session: { tempo: 120, meter: [4, 4], loop: { start: 0, end: 0 } } });
HX.on = HX.on || (() => {}); HX.emit = HX.emit || (() => {});
HX.beatsToSec = (b) => b * 60 / HX.S.session.tempo; HX.secToBeats = (s) => s * HX.S.session.tempo / 60;
P.load(['timemap.js', 'tempogrid.js']);
const MAP = { tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, ramped: false }, { bbt: { bar: 3, beat: 1 }, bpm: 60, ramped: false }],
  meters: [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }, { bbt: { bar: 3, beat: 1 }, divisionsPerBar: 3, noteValue: 4 }] };
"""


def function(script, name):
    js = (_pagejs.DAW_JS / script).read_text(encoding="utf-8")
    a = js.index("  function " + name + "(")
    return js[a:js.index("\n  }\n", a) + 5]


class Bars(unittest.TestCase):
    def test_a_place_in_a_clip_is_counted_in_the_bars_the_song_has_there(self):
        r = _pagejs.run(self, SETUP + r"""
const secToBeats = (s) => s * 2;
""" + function("envelope.js", "formatBbt") + function("clip_envelopes.js", "fmtBeatBbt") + r"""
run(async () => {
  const old = [fmtBeatBbt(5.5, { start: 8 }), formatBbt(2.75, { start: 8 })];
  HX.grid.set(MAP);
  /* from bar 3 a beat lasts 2 view beats and a bar 6 */
  out({ old, clip: [0, 2, 5.5, 6, 13].map((b) => fmtBeatBbt(b, { start: 8 })), audio: [0, 1, 3].map((s) => formatBbt(s, { start: 8 })),
        across: [0, 3.9, 4, 6].map((b) => fmtBeatBbt(b, { start: 4 })) });
});
""")
        self.assertEqual(r["old"], ["2.2.3", "2.2.3"])
        self.assertEqual(r["clip"], ["1.1.1", "1.2.1", "1.3.4", "2.1.1", "3.1.3"])
        self.assertEqual(r["audio"], ["1.1.1", "1.2.1", "2.1.1"])
        self.assertEqual(r["across"], ["1.1.1", "1.4.4", "2.1.1", "2.2.1"])

    def test_the_dj_screen_shows_the_bar_the_song_is_in(self):
        r = _pagejs.run(self, SETUP + "const barBeats = () => 4;\n" + function("dj.js", "fmtBbt") + r"""
run(async () => {
  const one = [fmtBbt(0), fmtBbt(9)];
  HX.grid.set(MAP);
  out({ one, map: [0, 7, 8, 10, 14, 22].map(fmtBbt) });
});
""")
        self.assertEqual(r["one"], ["1.1", "3.2"])
        self.assertEqual(r["map"], ["1.1", "2.4", "3.1", "3.2", "4.1", "5.2"])

    def test_the_tempo_readout_is_the_tempo_at_the_playhead_and_an_edit_there_leaves_the_first_one(self):
        r = _pagejs.run(self, SETUP + r"""
P.load(['transport.js']);
run(async () => {
  const text = { textContent: '' }, sent = [];
  HX.$ = (q) => (q === '#tempo' ? text : null);
  HX.S.session.tracks = []; HX.allTracks = () => []; HX.toast = () => {}; HX.log = () => {};
  const engine = JSON.parse(JSON.stringify(MAP)); engine.tempos[0].time = 0; engine.tempos[1].time = 4;
  HX.mcp = { connected: true, tools: ['tempo_get_map', 'tempo_set_points'], has: (n) => HX.mcp.tools.includes(n),
    call: async (n, a) => { if (n === 'tempo_get_map') return JSON.parse(JSON.stringify(engine)); sent.push(a.points[0]); engine.tempos[1].bpm = a.points[0].bpm; return {}; } };
  HX.grid.set(JSON.parse(JSON.stringify(MAP)));
  const at = (b) => { HX.T.stopBeat = b; HX.T.playing = false; return HX.tempo.here(); };
  const here = [at(0), at(7.9), at(8), at(20)];
  HX.tempo.previewBpm(70);
  const dragged = [text.textContent, HX.S.session.tempo];
  await HX.tempo.setBpm(72);
  out({ here, dragged, sent, first: HX.S.session.tempo, after: HX.tempo.here() });
});
""")
        self.assertEqual(r["here"], [120, 120, 60, 60])
        self.assertEqual(r["dragged"], ["70.00", 120])
        self.assertEqual(r["sent"], [{"bar": 3, "beat": 1, "bpm": 72}])
        self.assertEqual((r["first"], r["after"]), (120, 72))

    def test_every_lyric_line_without_a_time_gets_one_bar_of_the_song(self):
        r = _pagejs.run(self, SETUP + r"""
P.load(['lyrics.js']);
run(async () => {
  const at = (ls) => ls.map((l) => [l.start_beat, l.end_beat, Math.round(l.end_sec * 1000) / 1000]);
  const text = 'one\ntwo\nthree\nfour';
  const plain = at(HX.lyrics.parseRawText(text));
  HX.S.session.meter = [6, 8]; const eight = at(HX.lyrics.parseRawText('one\ntwo'));
  HX.S.session.meter = [4, 4];
  HX.grid.set(MAP);
  out({ plain, eight, map: at(HX.lyrics.parseRawText(text)), timed: at(HX.lyrics.parseRawText('[00:04] later\nnext')) });
});
""")
        self.assertEqual(r["plain"], [[0, 4, 2], [4, 8, 4], [8, 12, 6], [12, 16, 8]])
        self.assertEqual(r["eight"], [[0, 3, 1.5], [3, 6, 3]])
        self.assertEqual(r["map"], [[0, 4, 2], [4, 8, 4], [8, 14, 7], [14, 20, 10]])
        self.assertEqual(r["timed"], [[8, 14, 7], [14, 20, 10]])


if __name__ == "__main__":
    unittest.main()
