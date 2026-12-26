"""What went wrong for somebody who opens HypnoDAW for the first time, brings in a few recordings of their own and asks for
drums. Found by walking that day with the real engine. The page's own scripts are run in node."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import dawreview as DR
from hypnomix.project import ardour, model
from hypnomix.workflow import timing_project as TP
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


def session(folder, bpms, first=(2, 8)):
    """A session file whose bars follow a recording: a short first bar, then one tempo for every bar of 4/4."""
    sclock, quarters, tempos = 0.0, 0.0, []
    for i, bpm in enumerate(bpms):
        long = first[0] * 4 / first[1] if i == 0 else 4
        tempos.append(f'<Tempo npm="{bpm}" enpm="{bpm}" note-type="4" type="Constant" sclock="{round(sclock)}" quarters="{quarters:.0f}:0" bbt="{i + 1}|1|0" omega="0"/>')
        if i == 1:
            second = (round(sclock), quarters)
        sclock += long * 60 / bpm * 282240000
        quarters += long
    meters = f'<Meter note-value="{first[1]}" divisions-per-bar="{first[0]}" sclock="0" quarters="0:0" bbt="1|1|0"/>'
    if first != (4, 4):
        meters += f'<Meter note-value="4" divisions-per-bar="4" sclock="{second[0]}" quarters="{second[1]:.0f}:0" bbt="2|1|0"/>'
    f = Path(folder) / "Song.ardour"
    f.write_text('<?xml version="1.0"?><Session version="7003" name="Song" sample-rate="48000"><TempoMap superclocks-per-second="282240000"><Tempos>'
                 + "".join(tempos) + "</Tempos><Meters>" + meters + "</Meters></TempoMap></Session>", encoding="utf-8")
    return f


class WordsForAPersonWithoutAnAi(unittest.TestCase):
    def test_nothing_is_promised_that_only_an_ai_does(self):
        self.assertNotIn("listening agent", source("review_intake.js").lower())          # the measured checks do not listen

    def test_no_ai_is_said_to_have_found_what_the_measurements_found(self):
        """Review said "Gemini 4 Carbon + ... flagged 14 mix adjustments" in an app without any AI: the names were the ticked ones."""
        r = _pagejs.run(self, "const f = new Function('HX', " + repr(function_of("review.js", "buildListenerMixMasterSummary"))
                        + " + 'return buildListenerMixMasterSummary;')(HX);" + """
run(async () => out(f([{ severity: 'high', track: 'Bass', tool: 'timing', problem: 'late', fix: 'move it' }], [], [])));
""")
        self.assertTrue(r["shortSummary"].startswith("HypnoMix’s measurements flagged 1 mix adjustment"), r["shortSummary"])
        self.assertIn("buildListenerMixMasterSummary(L, listened ? activeModels : [], extraListenerNotes)", source("review.js"))

    def test_the_example_of_the_first_line_is_in_the_line(self):
        """In the bottom dock the examples below it are hidden, and the line ended with "for example:"."""
        line = re.search(r"line: 'Now I can see .+", source("assistant.js")).group(0)
        self.assertIn("for example “turn the ' + HX.esc(S.session.tracks[0].name.toLowerCase()) + ' down 2 dB”.'", line)

    def test_a_long_path_stays_inside_its_hover_text(self):
        css = (JS.parent / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn("overflow-wrap: anywhere", re.search(r"\n\.hx-tooltip \{(.*?)\n\}", css, re.S).group(1))


class UnsavedChangesOfAnotherSong(unittest.TestCase):
    def test_the_offer_goes_with_the_song_it_belongs_to(self):
        """A new, empty song said "Crash autosave found newer unsaved changes for this session": they were the last song's."""
        r = _pagejs.run(self, """
const f = new Function('h', 'HX', 'log', """ + repr(
            "let recoveryPromptKey = '', recoveryBannerActive = false;\n"
            "const showEngineNotice = (t) => log.push(t ? 'offer' : 'gone'), clearEngineNotice = () => showEngineNotice('');\n"
            + function_of("app.js", "showRecoveryBanner") + function_of("app.js", "endRecoveryOffer")
            + "return { show: showRecoveryBanner, end: endRecoveryOffer, dismiss: () => { recoveryBannerActive = false; } };") + """);
run(async () => {
  const log = [], b = f(() => ({}), {}, log), mine = { recovery_path: '/x/Mine.autosave.ardour', recovery_mtime: 5 };
  b.show(mine); b.show(mine);          // asked again and again: one offer
  b.end(); b.end();                    // a new song has none
  b.show(mine);                        // the first song is open again
  b.dismiss(); b.end(); b.show(mine);  // put away by the person: it stays away
  out({ log });
});
""")
        self.assertEqual(r["log"], ["offer", "gone", "offer"])
        self.assertRegex(source("app.js"), r"recovery_available\) showRecoveryBanner\(st\.autosave\);\n\s+else endRecoveryOffer\(\);")


class ReviewStaysAsItWas(unittest.TestCase):
    def test_a_fix_put_in_the_song_does_not_turn_a_beginner_into_an_earlier_user(self):
        """Review began as a guided chat. After the first fix and a reload it was the Advanced page, for somebody in Simple."""
        r = _pagejs.run(self, """
const kept = {}, page = () => {
  const window = { localStorage: { getItem: (k) => (k in kept ? kept[k] : null), setItem: (k, v) => { kept[k] = v; },
    key: (i) => Object.keys(kept)[i], get length() { return Object.keys(kept).length; } } };
  const G = { layout: null };
  new Function('G', 'window', 'document', """ + repr(
            "const PREF_LAYOUT_KEY = 'hx.review.layout', PREF_TRY_DISMISSED_KEY = 't', LEGACY_KEYS = ['hx.review.autoApply'];\n"
            + "".join(function_of("guided_review.js", f) for f in ("lsGet", "lsSet", "hasLegacyLocalState", "layoutFromPage", "initLayoutLocal"))
            + "initLayoutLocal();") + """)(G, window, { querySelector: () => null });
  return G.layout;
};
run(async () => {
  const seen = [page()];
  kept['hx.review.userEdits.v1:/x/Song.ardour'] = '{}';                  // what the first fix leaves behind
  seen.push(page());
  delete kept['hx.review.layout'];                                       // somebody who used the page before the guided Review came
  seen.push(page());
  out({ seen });
});
""")
        self.assertEqual(r["seen"], ["guided", "guided", "advanced"])


class ReviewOfASongThatFollowsItsPlaying(unittest.TestCase):
    BPMS = [94, 94, 96, 97, 95, 92, 90, 91, 94, 97, 98, 96, 93, 91]

    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix="hypnomix-first-day-")
        self.addCleanup(td.cleanup)
        self.folder = td.name

    def test_bars_are_the_bars_of_the_song(self):
        """Review counted every bar as long as the short first one, at the tempo of the first bar: bar 3 was called bar 6."""
        p = ardour.read(session(self.folder, self.BPMS))
        self.assertEqual((p.meter_text, p.beats_per_bar, p.lead_in, p.meter_changes), ("4/4", 4, 3, 0))
        self.assertEqual(p.warnings, [])                                        # "bar numbers assume" is not true any more
        at = 60 / 94                                                              # the first whole bar begins after one beat
        for bar, bpm in enumerate(self.BPMS[1:], 2):
            self.assertAlmostEqual(p.bar(at), bar, places=4)
            self.assertAlmostEqual(p.seconds_at((bar - 1) * 4), at, places=4)
            self.assertEqual(p.where(at + 0.01), f"{bar}.1.01")
            at += 240 / bpm

    def test_a_song_with_one_tempo_is_counted_as_before(self):
        p = ardour.read(session(self.folder, [120], first=(4, 4)))
        self.assertIsNone(p.clock)
        self.assertEqual((p.lead_in, p.bar(8), p.where(2.5), p.seconds_at(8)), (0, 5, "2.2.01", 4))
        other = model.Project(path=Path("x"), daw="reaper", tempo=90, beats_per_bar=3)
        self.assertAlmostEqual(other.bar(10), 6)

    def test_players_on_the_beat_are_not_called_late(self):
        """The hits were laid on one steady tempo, so a player who was right on the song's own beat was "62 ms late"."""
        p = ardour.read(session(self.folder, self.BPMS))
        wav = Path(self.folder) / "Bass.wav"
        wav.write_bytes(b"")
        clip = model.Clip(name="Bass", start=0.0, length=40.0, takes=[model.Take(name="Bass", path=wav)])
        p.tracks = [model.Track(name="Bass", index=0, clips=[clip])]
        late = 20

        def onsets(c):
            hits = [p.seconds_at(3 + q) for q in range(4 * len(self.BPMS) - 6)]
            hits[late] += 0.070                                                  # one that really is late
            return [{"t": t, "src": t, "strength": 1.0} for t in hits]
        with mock.patch.object(TP, "item_onsets", onsets):
            tracks, issues, notes = TP.analyse(p, ["Bass"], bass=("Bass",))
        self.assertLess(notes["looseness"], 0.002)
        found = TP.findings(p, tracks, issues, notes)
        self.assertEqual([f["where"].split(".")[0] for f in found], ["6"])       # quarter 3 + 20 is bar 6, beat 4
        self.assertRegex(found[0]["problem"], r"\b(69|70) ms late")
        self.assertAlmostEqual(DR.seconds_of(found[0], p.tempo, 4), p.seconds_at(23) + 0.070, places=3)

    def test_a_tone_is_not_a_bar_and_a_bar_is_where_the_song_has_it(self):
        """A finding at "887 Hz" was put at bar 887, half an hour after the end of a song of 82 seconds."""
        for tone in ("887 Hz", "7071 Hz", "2.5 kHz", "224.5 Hz"):
            self.assertIsNone(DR.seconds_of({"where": tone}, 94, 4), tone)
        self.assertEqual(DR.seconds_of({"where": "3.1.01"}, 120, 4), 4.0)
        source = session(self.folder, self.BPMS)
        self.assertEqual(DR._grid(source)[:2], (94.0, 4))
        there = DR._BAR_TIMES[str(source)]
        self.assertAlmostEqual(DR.seconds_of({"where": "3.1.01"}, 94, 4, there), 5 * 60 / 94, places=4)


if __name__ == "__main__":
    unittest.main()
