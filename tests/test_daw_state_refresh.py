"""HypnoMix Studio's page after a recording and after a scan (r16 fix-state-refresh): a take shows on the Arrangement
when the recording stops (the armed tracks are read again, no view switch needed), Save and scan clears the unsaved dot,
and the Snapshots list hears of a snapshot the moment Apply has written it.

transport.js runs on the stand-in page of test_daw_keys; live.js, review.js and app.js are held to the source."""
import unittest
from pathlib import Path

from tests.test_daw_transport_loop import ENGINE, run_js
from tests.test_daw_keys import TRACKS

JS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js"


def read(name):
    return (JS / name).read_text(encoding="utf-8")


STOP = r"""
var timers = [], refreshed = [];
setTimeout = function (f, ms) { timers.push([f, ms]); return 1; };
HX.refreshRegions = function (ids) { refreshed.push(ids.slice()); return Promise.resolve(); };
HX.S.session.tracks[0].arm = true; HX.S.session.tracks[1].arm = true; HX.S.session.tracks[1].real = false;
HX.mcp.stop = function () { return Promise.resolve({}); };
HX.mcp.play = function () { return Promise.resolve({}); };
function settle(f) { var p = Promise.resolve(); for (var i = 0; i < 6; i++) p = p.then(function () {}); p.then(f); }
"""


class StopAfterRecording(unittest.TestCase):
    FILES = ["store.js", "transport.js"]

    def test_stopping_a_recording_reads_the_armed_real_tracks_again_after_300_ms(self):
        r = run_js(self, TRACKS + ENGINE + STOP + r"""
HX.T.playing = true; HX.T.rec = true;
HX.stop();
settle(function () {
  var delays = timers.map(function (t) { return t[1]; }), before = refreshed.length;
  timers.filter(function (t) { return t[1] === 300; }).forEach(function (t) { t[0](); });
  print(JSON.stringify({ delays: delays, before: before, after: refreshed }));
});
""", self.FILES)
        self.assertIn(300, r["delays"])
        self.assertEqual(r["before"], 0)
        self.assertEqual(r["after"], [["a"]])                       # Drums is armed and real; Bass is armed but not the engine's

    def test_a_stop_without_recording_reads_nothing_more(self):
        r = run_js(self, TRACKS + ENGINE + STOP + r"""
HX.T.playing = true; HX.T.rec = false;
HX.stop();
settle(function () { print(JSON.stringify({ delays: timers.map(function (t) { return t[1]; }), n: refreshed.length })); });
""", self.FILES)
        self.assertNotIn(300, r["delays"])
        self.assertEqual(r["n"], 0)

    def test_the_regions_round_always_includes_the_armed_tracks(self):
        live = read("live.js")
        self.assertIn("const armed = withRegions.filter((t) => t.arm);", live)
        self.assertIn("...slice('regions', withRegions, S.ui.trackId), ...armed", live)


class SaveAndScanAndSnapshots(unittest.TestCase):
    def test_the_scan_clears_the_unsaved_dot(self):
        app, rv = read("app.js"), read("review.js")
        self.assertIn("HX.markSaved = function () { HX.dirty = false; dirtyAt = performance.now(); syncSave(); };", app)
        self.assertIn("if (HX.markSaved) HX.markSaved();", rv)

    def test_a_written_snapshot_refreshes_the_snapshots_list(self):
        rv = read("review.js")
        self.assertIn("R.lastOut = r.out; R.confirm = 'open';\n          if (HX.refreshSnapshots) HX.refreshSnapshots()", rv)


if __name__ == "__main__":
    unittest.main()
