"""What went wrong for somebody who opens HypnoDAW for the first time, brings in a few recordings of their own and asks for
drums. Found by walking that day with the real engine. The page's own scripts are run in node."""
import re
import unittest

from tests import _pagejs
from tests.test_daw_keys import TRACKS
from tests.test_daw_transport_loop import ENGINE, run_js

JS = _pagejs.DAW_JS


def source(name):
    return (JS / name).read_text(encoding="utf-8")


def function_of(name, function):
    """One function of a page script, as it stands there (it ends at the first closing brace of its own indentation)."""
    found = re.search(r"\n  function " + function + r"\(.*?\n  }\n", source(name), re.S)
    assert found, name + " has no function " + function
    return found.group(0)


GRID = """
P.load(['util.js', 'store.js', 'timemap.js', 'tempogrid.js']);
HX.S.session = { tempo: 94, sampleRate: 48000, tracks: [], returns: [], master: { id: 'master' }, meter: [4, 4], lengthBeats: 120, loop: { on: false } };
/* what "Tempo set" leaves behind for a recording that starts a moment before its first bar: a short bar 1, then 4/4 */
const PICKUP = { tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 94, ramped: false }],
  meters: [{ bbt: { bar: 1 }, divisionsPerBar: 2, noteValue: 8 }, { bbt: { bar: 2 }, divisionsPerBar: 4, noteValue: 4 }] };
const PLAIN = { tempos: PICKUP.tempos, meters: [{ bbt: { bar: 1 }, divisionsPerBar: 4, noteValue: 4 }] };
"""


class PartsForARecordingWithALeadIn(unittest.TestCase):
    def test_a_part_is_asked_for_in_the_songs_own_bars(self):
        """The short first bar was taken for the song's bar: drums came in one-beat bars, without a snare."""
        for name in ("ask_ai_selection.js", "gen_sidebar.js"):
            r = _pagejs.run(self, GRID + "const beatsPerBar = new Function('HX', " + repr(function_of(name, "beatsPerBar")) + " + 'return beatsPerBar;')(HX);" + """
run(async () => {
  HX.grid.set(PICKUP);
  const pickup = [HX.grid.pickup(), beatsPerBar(1), beatsPerBar(), beatsPerBar(5)];
  HX.grid.set(PLAIN);
  out({ pickup, plain: [beatsPerBar(1), beatsPerBar(5)] });
});
""")
            self.assertEqual(r["pickup"], [True, 4, 4, 4], name)
            self.assertEqual(r["plain"], [4, 4], name)

    def test_the_whole_song_begins_at_its_first_whole_bar(self):
        r = _pagejs.run(self, GRID + "const S = HX.S; const partRange = new Function('HX', 'S', " + repr(function_of("app.js", "partRange")) + " + 'return partRange;')(HX, S);" + """
run(async () => {
  S.ui = S.ui || {};
  HX.grid.set(PICKUP); const lead = [partRange().startBeat, HX.barStart(2)];
  HX.grid.set(PLAIN); out({ lead, plain: partRange().startBeat });
});
""")
        self.assertEqual(r["lead"], [1, 1])
        self.assertEqual(r["plain"], 0)


class RecordButton(unittest.TestCase):
    FILES = ["store.js", "transport.js"]
    LIVE = """
HX.mcp.connected = true; HX.liveEngine.rec = ok('L.rec'); var said = []; HX.toast = function (t) { said.push(String(t)); };
"""

    def test_record_is_off_after_stop_as_it_is_in_the_engine(self):
        """It stayed lit, so the next press switched Record off and the second take was never recorded."""
        r = run_js(self, TRACKS + ENGINE + self.LIVE + """
HX.allTracks()[0].arm = true; HX.T.rec = true; HX.T.playing = true;
HX.stop();
later(function () { later(function () { later(function () { print(JSON.stringify({ rec: HX.T.rec, stopped: calls.indexOf('stop:') >= 0 })); }); }); });
""", self.FILES)
        self.assertEqual(r, {"rec": False, "stopped": True})

    def test_record_with_no_armed_track_says_so(self):
        r = run_js(self, TRACKS + ENGINE + self.LIVE + """
HX.allTracks().forEach(function (t) { t.arm = false; });
HX.toggleRec(); var none = said.slice(); HX.toggleRec(); said.length = 0;
HX.allTracks()[0].arm = true; HX.toggleRec();
print(JSON.stringify({ none: none, armed: said, rec: HX.T.rec }));
""", self.FILES)
        self.assertEqual(len(r["none"]), 1)
        self.assertIn("no track is armed", r["none"][0])
        self.assertEqual(r["armed"], [])
        self.assertTrue(r["rec"])


class TheTempoButtonKnowsTheSongsBars(unittest.TestCase):
    def test_the_page_says_when_the_bars_are_known_again(self):
        """After a track was added the session is read again; the button was drawn before its bars were, and said the
        tempo was not in the song."""
        r = _pagejs.run(self, GRID + """
run(async () => {
  HX.grid.load = async () => { HX.grid.set(PICKUP); };
  const seen = [];
  HX.on('grid-read', () => seen.push(!!HX.grid.map));
  HX.emit('session');
  const before = seen.length;
  await new Promise((r) => setTimeout(r, 20));
  out({ before, seen });
});
""")
        self.assertEqual(r, {"before": 0, "seen": [True]})
        self.assertIn("HX.on('grid-read', () => { if (state.shown) renderBar(); });", source("tempo_map_lane.js"))


    def test_a_song_opened_again_is_not_said_to_have_no_tempo_map(self):
        lane = source("tempo_map_lane.js")
        rule = re.search(r"const songHasMap = (.+);", lane).group(1)
        r = _pagejs.run(self, GRID + "const has = new Function('HX', " + repr("return " + rule + ";") + """)(HX);
run(async () => {
  const seen = [];
  HX.grid.set(null); seen.push(has());
  HX.grid.set(PLAIN); seen.push(has());
  HX.grid.set({ tempos: [PLAIN.tempos[0], { bbt: { bar: 2, beat: 1 }, bpm: 95, ramped: false }], meters: PLAIN.meters }); seen.push(has());
  out(seen);
});
""")
        self.assertEqual(r, [False, False, True])
        self.assertIn("songHasMap() ? 'Your song has its tempo map' : 'No tempo map yet'", lane)


class TheFirstFilesOfASong(unittest.TestCase):
    def test_an_empty_song_offers_its_start_first(self):
        """Play had been tried on the empty song, so the first recordings landed in bar 10, after 18 seconds of nothing."""
        a = source("arrange.js")
        rule = re.search(r"const atStart = (.+);", a).group(1)
        r = _pagejs.run(self, "const atStart = new Function('HX', " + repr("return " + rule + ";") + """);
const page = (pos, clips) => atStart({ pos: () => pos, allTracks: () => clips.map((c) => ({ clips: c })) });
run(async () => { out([page(36, []), page(36, [[]]), page(36, [[], [{}]]), page(0, [])]); });
""")
        self.assertEqual(r, [True, True, False, False])
        box = a[a.index(rule):a.index("Nothing imported", a.index(rule))]
        self.assertLess(box.index("at the start of the song"), box.index("New tracks, at the playhead"))   # the first choice is the one taken
        self.assertIn("where.value === 'start' ? 0 : HX.pos()", box)
        self.assertEqual(box.count("beat: beatFor()"), 2)                       # chosen files and pasted paths


if __name__ == "__main__":
    unittest.main()
