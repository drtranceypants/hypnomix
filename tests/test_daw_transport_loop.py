"""HypnoMix Studio's transport on the engine: the loop button, the end of the song, and plug-in undo after a reorder.

Found with the real engine on its silent backend: turning the loop on while stopped started the engine playing (the
page still said stopped), a new session's loop sat past the end of a short song, playing to the end left the engine
rolling, and after a plug-in was dragged to another place the undo of "Add ..." was refused. transport.js runs here on
the stand-in page of test_daw_keys; the plug-in sums are the lines of live.js themselves."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_daw_keys import FAKE_DOM, TRACKS
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"



def run_js(case, body, files):
    """test_daw_keys' stand-in page, with the frame clock transport.js starts when it loads (never run here)"""
    cmd = _jscheck.need_runner(case)
    src = FAKE_DOM + "function requestAnimationFrame() { return 1; }\n" + "".join((JS / f).read_text(encoding="utf-8") + "\n" for f in files) + body
    with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


ENGINE = r"""
var calls = [], now = 0;
performance.now = function () { return now; };
HX.S.session.tempo = 120; HX.S.session.lengthBeats = 64; HX.S.session.loop = { on: false, start: 8, end: 16 };
var ok = function (name) { return function () { calls.push(name + ':' + Array.prototype.slice.call(arguments).join(',')); return Promise.resolve({}); }; };
HX.mcp.play = ok('play'); HX.mcp.stop = ok('stop'); HX.mcp.locate = ok('locate'); HX.mcp.loopToggle = ok('loopToggle'); HX.mcp.loopRange = ok('loopRange');
HX.liveEngine = { kick: function () {}, loop: ok('L.loop') };
HX.toast = function () {}; HX.exportBusy = function () { return false; };
function later(f) { Promise.resolve().then(function () { return Promise.resolve(); }).then(function () { return Promise.resolve(); }).then(f); }
"""


class LoopButton(unittest.TestCase):
    FILES = ["store.js", "transport.js"]

    def test_turning_the_loop_on_while_stopped_only_sets_its_range(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.toggleLoop();
later(function () { print(JSON.stringify({ calls: calls, on: HX.S.session.loop.on, playing: HX.T.playing })); });
""", self.FILES)
        self.assertEqual(r["calls"], ["L.loop:true,true"])     # rangeOnly: the engine is not told to play the loop
        self.assertTrue(r["on"])
        self.assertFalse(r["playing"])

    def test_play_with_the_loop_on_starts_inside_the_loop(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.S.session.loop.on = true; HX.T.stopBeat = 40;
HX.play();
later(function () { print(JSON.stringify({ calls: calls, playing: HX.T.playing, from: HX.T.anchorBeat })); });
""", self.FILES)
        self.assertTrue(r["playing"])
        self.assertEqual(r["from"], 8)                           # outside the loop: it starts at the loop's start
        self.assertIn("L.loop:true", r["calls"])                 # the engine plays the loop (range, then loop play)
        self.assertFalse([c for c in r["calls"] if c.startswith("play:")])

    def test_play_after_go_to_start_starts_at_the_start_not_an_old_insert_marker(self):
        # the HypnoDAW pass: a click at bar 319, then Go to start and Play, played from bar 319 (past the song's end)
        r = run_js(self, TRACKS + ENGINE + r"""
HX.S.ui = HX.S.ui || {}; HX.S.ui.view = 'arrange'; HX.S.ui.insertBeat = 1272;
HX.goToStart();
later(function () { HX.play(); later(function () {
  print(JSON.stringify({ playing: HX.T.playing, from: HX.T.anchorBeat, insert: HX.S.ui.insertBeat })); }); });
""", self.FILES)
        self.assertTrue(r["playing"])
        self.assertEqual(r["from"], 0)
        self.assertEqual(r["insert"], 0)

    def test_turning_the_loop_off_while_playing_plays_on(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.S.session.loop.on = true; HX.T.playing = true; HX.T.anchorBeat = 9;
HX.toggleLoop();
later(function () { print(JSON.stringify({ calls: calls, playing: HX.T.playing })); });
""", self.FILES)
        self.assertEqual(r["calls"], ["L.loop:false,false"])
        self.assertTrue(r["playing"])

    def test_live_loop_takes_a_range_only_call_and_a_loop_inside_a_new_song(self):
        live = (JS / "live.js").read_text(encoding="utf-8")
        self.assertIn("L.loop = async function (on, rangeOnly)", live)
        self.assertIn("if (rangeOnly) return", live)
        self.assertIn("S.session.loop.start = 0; S.session.loop.end = 4 * (", live)   # the first four bars, not the demo song's 25 to 41

    def test_rapid_play_then_stop_while_locate_pending_does_not_play_or_loop(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.S.session.sampleRate = 48000;
HX.S.session.loop.on = true;
HX.T.stopBeat = 40;
var pendingResolvers = [];
HX.mcp.locate = function (sample) {
  calls.push('locate:' + sample);
  return new Promise(function (resolve) { pendingResolvers.push(resolve); });
};

/* Double-click #btnPlay (HX.toggle() twice) while locate is still pending */
HX.toggle();
var playingMid = HX.T.playing;
HX.toggle();
var playingAfterStop = HX.T.playing;
var callsBeforeResolve = calls.slice();

pendingResolvers[0]({});
later(function () {
  var afterLoopStop = {
    playingMid: playingMid,
    playingAfterStop: playingAfterStop,
    callsBeforeResolve: callsBeforeResolve,
    playingAfterLocate: HX.T.playing,
    callsAfterLocate: calls.slice(),
  };

  /* Same race without loop (HX.mcp.play() branch) and with freezeTransport() */
  calls = []; pendingResolvers = [];
  HX.S.session.loop.on = false;
  HX.play(16);
  HX.stop();
  pendingResolvers[0]({});
  later(function () {
    var afterNoLoopStop = { playing: HX.T.playing, calls: calls.slice() };

    calls = []; pendingResolvers = [];
    HX.play(12);
    HX.freezeTransport();
    pendingResolvers[0]({});
    later(function () {
      var afterFreeze = { playing: HX.T.playing, calls: calls.slice() };

      /* Play -> Stop -> Play: stale first locate must NOT trigger play/loop before second locate finishes */
      calls = []; pendingResolvers = [];
      HX.S.session.loop.on = true;
      HX.play(8);
      HX.stop();
      HX.play(24);
      pendingResolvers[0]({});
      later(function () {
        var afterStaleFirstLocate = { playing: HX.T.playing, calls: calls.slice(), anchorBeat: HX.T.anchorBeat };
        pendingResolvers[1]({});
        later(function () {
          print(JSON.stringify({
            afterLoopStop: afterLoopStop,
            afterNoLoopStop: afterNoLoopStop,
            afterFreeze: afterFreeze,
            afterStaleFirstLocate: afterStaleFirstLocate,
            afterSecondLocate: { playing: HX.T.playing, calls: calls.slice(), anchorBeat: HX.T.anchorBeat },
          }));
        });
      });
    });
  });
});
""", self.FILES)
        ls = r["afterLoopStop"]
        self.assertTrue(ls["playingMid"])
        self.assertFalse(ls["playingAfterStop"])
        # queueTransport serialises stop after the in-flight locate finishes (never concurrently before resolve)
        self.assertEqual(ls["callsBeforeResolve"], ["locate:192000"])
        self.assertFalse(ls["playingAfterLocate"])
        self.assertEqual(ls["callsAfterLocate"], ["locate:192000", "stop:"])

        self.assertFalse(r["afterNoLoopStop"]["playing"])
        self.assertEqual(r["afterNoLoopStop"]["calls"], ["locate:384000", "stop:"])

        self.assertFalse(r["afterFreeze"]["playing"])
        self.assertEqual(r["afterFreeze"]["calls"], ["locate:288000"])

        self.assertTrue(r["afterStaleFirstLocate"]["playing"])
        self.assertEqual(r["afterStaleFirstLocate"]["anchorBeat"], 24)
        self.assertEqual(r["afterStaleFirstLocate"]["calls"], ["locate:192000", "stop:", "locate:576000"])

        self.assertTrue(r["afterSecondLocate"]["playing"])
        self.assertEqual(r["afterSecondLocate"]["anchorBeat"], 24)
        self.assertEqual(r["afterSecondLocate"]["calls"], ["locate:192000", "stop:", "locate:576000", "L.loop:true"])

    def test_rapid_stop_during_loop_range_or_loop_toggle_serializes_cleanly(self):
        live = (JS / "live.js").read_text(encoding="utf-8")
        self.assertIn("if (stopGuard && (!T.playing || T.lastStop !== stopAt)) return", live)
        r = run_js(self, TRACKS + ENGINE + r"""
HX.S.session.sampleRate = 48000;
HX.S.session.loop.on = true;
HX.T.stopBeat = 40;
HX.T.lastStop = 0;

/* Realistic L.loop that waits on loopRange and loopToggle */
var pendingRange = [], pendingToggle = [], pendingStop = [];
HX.mcp.loopRange = function () { calls.push('loopRange'); return new Promise(function (res) { pendingRange.push(res); }); };
HX.mcp.loopToggle = function (on) { calls.push('loopToggle:' + on); return new Promise(function (res) { pendingToggle.push(res); }); };
HX.mcp.stop = function () { calls.push('stop'); return new Promise(function (res) { pendingStop.push(res); }); };
HX.liveEngine.loop = async function (on, rangeOnly) {
  var stopGuard = !rangeOnly && !!on;
  var stopAt = HX.T.lastStop;
  if (on) await HX.mcp.loopRange(0, 100);
  if (rangeOnly) return;
  if (stopGuard && (!HX.T.playing || HX.T.lastStop !== stopAt)) return;
  await HX.mcp.loopToggle(on);
  HX.T.graceUntil = performance.now() + 500;
};

function flush(cb) {
  var n = 20;
  (function step() {
    if (--n <= 0) cb();
    else Promise.resolve().then(step);
  })();
}

/* Case 1: Stop arrives while loopRange is in flight -> loopToggle must NOT be sent, stop sent once range settles */
HX.toggle();
flush(function () {
  now = 75;
  HX.toggle();
  var beforeRangeSettles = calls.slice();
  pendingRange[0]({});
  flush(function () {
    pendingStop[0]({});
    flush(function () {
      var case1 = { callsBefore: beforeRangeSettles, callsAfter: calls.slice(), playing: HX.T.playing };

      /* Case 2: Stop arrives while loopToggle is already in flight -> stop MUST wait until loopToggle resolves */
      calls = []; pendingRange = []; pendingToggle = []; pendingStop = [];
      HX.toggle();
      flush(function () {
        pendingRange[0]({});
        flush(function () {
          now = 150;
          HX.toggle();
          var beforeToggleSettles = calls.slice();
          pendingToggle[0]({});
          flush(function () {
            pendingStop[0]({});
            flush(function () {
              var case2 = { callsBefore: beforeToggleSettles, callsAfter: calls.slice(), playing: HX.T.playing };

              /* Case 3: Starting from playing, double-click Stop -> Play waits for in-flight stop before locating */
              calls = []; pendingRange = []; pendingToggle = []; pendingStop = [];
              HX.T.playing = true; HX.T.anchorBeat = 8;
              HX.toggle();
              now = 225;
              HX.toggle();
              var beforeStopSettles = calls.slice();
              pendingStop[0]({});
              flush(function () {
                pendingRange[0]({});
                flush(function () {
                  pendingToggle[0]({});
                  flush(function () {
                    print(JSON.stringify({
                      case1: case1,
                      case2: case2,
                      case3: { callsBefore: beforeStopSettles, callsAfter: calls.slice(), playing: HX.T.playing },
                    }));
                  });
                });
              });
            });
          });
        });
      });
    });
  });
});
""", self.FILES)
        self.assertEqual(r["case1"]["callsBefore"], ["locate:192000", "loopRange"])
        self.assertEqual(r["case1"]["callsAfter"], ["locate:192000", "loopRange", "stop"])
        self.assertFalse(r["case1"]["playing"])

        self.assertEqual(r["case2"]["callsBefore"], ["locate:192000", "loopRange", "loopToggle:true"])
        self.assertEqual(r["case2"]["callsAfter"], ["locate:192000", "loopRange", "loopToggle:true", "stop"])
        self.assertFalse(r["case2"]["playing"])

        self.assertEqual(r["case3"]["callsBefore"], ["stop"])
        self.assertEqual(r["case3"]["callsAfter"], ["stop", "locate:192000", "loopRange", "loopToggle:true"])
        self.assertTrue(r["case3"]["playing"])

    def test_stop_while_play_locate_pending_serializes_stop_after_locate_even_on_locate_error_or_double_stop(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.S.session.sampleRate = 48000;
HX.S.session.loop.on = true;
HX.T.stopBeat = 40;
HX.exportRefused = function (e) { return !!(e && /-32003/.test(e.message)); };

function flush(cb) {
  var n = 12;
  (function step() {
    if (--n <= 0) cb();
    else Promise.resolve().then(step);
  })();
}

/* Case 1: Stop pressed while Play's locate rejects -> transport_stop MUST still run after locate settles, never play/loop */
var locReject = null;
HX.mcp.locate = function (sample) {
  calls.push('locate:' + sample);
  return new Promise(function (_, reject) { locReject = reject; });
};
HX.play();
HX.stop();
var c1Before = calls.slice();
locReject(new Error('locate failed'));
flush(function () {
  var case1 = { before: c1Before, after: calls.slice(), playing: HX.T.playing };

  /* Case 2: Double-stop while Play's locate is pending -> locate -> stop -> locate:0, never play/loop */
  calls = [];
  var locResolvers = [];
  HX.mcp.locate = function (sample) {
    calls.push('locate:' + sample);
    return new Promise(function (resolve) { locResolvers.push(resolve); });
  };
  HX.play();
  HX.stop();
  HX.stop();
  var c2Before = calls.slice();
  locResolvers[0]({});
  flush(function () {
    var c2AfterFirst = calls.slice();
    if (locResolvers[1]) locResolvers[1]({});
    flush(function () {
      var case2 = { before: c2Before, afterFirst: c2AfterFirst, afterAll: calls.slice(), playing: HX.T.playing };

      /* Case 3: Play(8) -> Stop (stop rejects with -32003) -> Play(24): superseded stop error must NOT clear Play(24)'s playing/graceUntil */
      calls = [];
      locResolvers = [];
      var stopReject = null;
      HX.mcp.stop = function () {
        calls.push('stop:');
        return new Promise(function (_, reject) { stopReject = reject; });
      };
      now = 500;
      HX.play(8);
      HX.stop();
      HX.play(24);
      locResolvers[0]({});
      flush(function () {
        stopReject(new Error('-32003 export busy'));
        flush(function () {
          var midGrace = HX.T.graceUntil;
          var midPlaying = HX.T.playing;
          if (locResolvers[1]) locResolvers[1]({});
          flush(function () {
            print(JSON.stringify({
              case1: case1,
              case2: case2,
              case3: { midGrace: midGrace, midPlaying: midPlaying, playing: HX.T.playing, calls: calls.slice() },
            }));
          });
        });
      });
    });
  });
});
""", self.FILES)
        self.assertEqual(r["case1"]["before"], ["locate:192000"])
        self.assertEqual(r["case1"]["after"], ["locate:192000", "stop:"])
        self.assertFalse(r["case1"]["playing"])

        self.assertEqual(r["case2"]["before"], ["locate:192000"])
        self.assertEqual(r["case2"]["afterFirst"], ["locate:192000", "stop:", "locate:0"])
        self.assertEqual(r["case2"]["afterAll"], ["locate:192000", "stop:", "locate:0"])
        self.assertFalse(r["case2"]["playing"])

        self.assertTrue(r["case3"]["midPlaying"], r["case3"])
        self.assertGreater(r["case3"]["midGrace"], 500, r["case3"])
        self.assertTrue(r["case3"]["playing"], r["case3"])
        self.assertEqual(r["case3"]["calls"], ["locate:192000", "stop:", "locate:576000", "L.loop:true"])


class EndOfTheSong(unittest.TestCase):
    def test_plain_arrangement_playback_stops_at_song_end_without_growing_length(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.T.playing = true; HX.T.rec = false; HX.T.anchorBeat = 60; HX.T.anchorT = 0;
now = 1000; var mid = HX.pos();                                  /* 2 beats a second: beat 62 */
var before = calls.slice();
now = 3000; var end = HX.pos();                                  /* reaches beat 64 with no rec / no Session clips */
later(function () { print(JSON.stringify({ mid: mid, before: before, end: end, len: HX.S.session.lengthBeats, calls: calls, playing: HX.T.playing })); });
""", ["store.js", "transport.js"])
        self.assertEqual(r["mid"], 62)
        self.assertEqual(r["before"], [])
        self.assertEqual(r["end"], 64)
        self.assertEqual(r["len"], 64)                           # lengthBeats never inflated by plain playback
        self.assertFalse(r["playing"])
        self.assertEqual(r["calls"], ["stop:"])                  # plain Arrangement stops engine at song end

    def test_the_mock_session_sends_nothing_on_plain_end_stop(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.mcp.connected = false;
HX.T.playing = true; HX.T.rec = false; HX.T.anchorBeat = 60; HX.T.anchorT = 0; now = 3000; HX.pos();
later(function () { print(JSON.stringify({ calls: calls, playing: HX.T.playing, len: HX.S.session.lengthBeats })); });
""", ["store.js", "transport.js"])
        self.assertEqual(r["calls"], [])
        self.assertFalse(r["playing"])
        self.assertEqual(r["len"], 64)

    def test_recording_past_song_end_keeps_rolling_without_inflating_length_beats(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.T.playing = true; HX.T.rec = true; HX.T.anchorBeat = 62; HX.T.anchorT = 0;
now = 4000; var past = HX.pos();                                 /* beat 70 */
later(function () { print(JSON.stringify({ past: past, len: HX.S.session.lengthBeats, viewLen: HX.S.ui.viewLengthBeats, calls: calls, playing: HX.T.playing, rec: HX.T.rec })); });
""", ["store.js", "transport.js"])
        self.assertEqual(r["past"], 70)
        self.assertTrue(r["playing"])
        self.assertTrue(r["rec"])
        self.assertEqual(r["calls"], [])
        self.assertEqual(r["len"], 64)                           # song length stays 64 until real regions are captured
        self.assertNotIn("viewLen", r)

    def test_session_clips_playing_or_pending_past_song_end_keep_rolling_without_inflating_length_beats(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.T.playing = true; HX.T.rec = false; HX.T.anchorBeat = 62; HX.T.anchorT = 0;
HX.cues = { hasActive: function () { return true; }, hasPending: function () { return false; } };
now = 4000; var pastActive = HX.pos();                           /* beat 70 */
HX.cues = { hasActive: function () { return false; }, hasPending: function () { return true; } };
now = 5000; var pastPending = HX.pos();                          /* beat 72 */
later(function () { print(JSON.stringify({ pastActive: pastActive, pastPending: pastPending, len: HX.S.session.lengthBeats, viewLen: HX.S.ui.viewLengthBeats, calls: calls, playing: HX.T.playing })); });
""", ["store.js", "transport.js"])
        self.assertEqual(r["pastActive"], 70)
        self.assertEqual(r["pastPending"], 72)
        self.assertTrue(r["playing"])
        self.assertEqual(r["calls"], [])
        self.assertEqual(r["len"], 64)
        self.assertNotIn("viewLen", r)

    def test_locate_allows_positions_past_song_end_without_inflating_length_beats(self):
        r = run_js(self, TRACKS + ENGINE + r"""
HX.S.session.sampleRate = 48000;
HX.locate(80);
var at80 = HX.pos(), lenAfter = HX.S.session.lengthBeats, viewLen = HX.S.ui.viewLengthBeats;
HX.locate(-12);
var atNeg = HX.pos();
later(function () { print(JSON.stringify({ at80: at80, lenAfter: lenAfter, viewLen: viewLen, atNeg: atNeg, calls: calls })); });
""", ["store.js", "transport.js"])
        self.assertEqual(r["at80"], 80)
        self.assertEqual(r["lenAfter"], 64)                      # locating past end never inflates song length
        self.assertNotIn("viewLen", r)
        self.assertEqual(r["atNeg"], 0)
        self.assertEqual(r["calls"], ["locate:1920000", "locate:0"])


HARNESS = r"""
var print = (typeof print === 'function') ? print : function (s) { console.log(s); };
var S = { history: [], future: [] }, L = {};
function step(label, tid, before, after) { return { label: label, ops: [{ trackId: tid, param: 'plugChain', key: label, before: before, after: after }] }; }
function sp(name, index) { return { name: name, index: index, uniqueId: name, params: [] }; }
"""


class PlugInUndoFollowsTheChain(unittest.TestCase):
    def run_live(self, body):
        run = _jscheck.need_runner(self)
        live = (JS / "live.js").read_text(encoding="utf-8")
        a, b = live.index("  L.movedIndex = "), live.index("  /* ── 7. the browser")
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            f = Path(tmp) / "check.js"
            f.write_text(HARNESS + live[a:b] + body, encoding="utf-8")
            r = subprocess.run(run + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_where_each_place_goes_when_one_plug_in_moves(self):
        r = self.run_live(r"""
print(JSON.stringify({ up: [0, 1, 2, 3].map(function (i) { return L.movedIndex(i, 2, 0); }),
                       down: [0, 1, 2, 3].map(function (i) { return L.movedIndex(i, 0, 2); }) }));
""")
        self.assertEqual(r["up"], [1, 2, 0, 3])                  # the third went first: the two before it move along
        self.assertEqual(r["down"], [2, 0, 1, 3])

    def test_add_and_remove_steps_follow_a_move_on_their_own_track_only(self):
        r = self.run_live(r"""
var t = { id: 'a' };
S.history = [step('Add Comp', 'a', null, sp('Comp', 0)), step('Add Delay', 'a', null, sp('Delay', 1)), step('Add EQ', 'a', null, sp('EQ', 2)),
             step('Add EQ', 'b', null, sp('EQ', 2))];
S.future = [step('Remove Gate', 'a', sp('Gate', 1), null)];
L.plugMoved(t, 2, 0);
print(JSON.stringify({ h: S.history.map(function (e) { return e.ops[0].after.index; }), f: S.future[0].ops[0].before.index }));
""")
        self.assertEqual(r["h"], [1, 2, 0, 2])
        self.assertEqual(r["f"], 2)

    def test_a_plug_in_going_in_or_out_moves_the_places_after_it(self):
        r = self.run_live(r"""
var t = { id: 'a' }, own = sp('EQ', 0);
S.history = [step('Add Comp', 'a', null, sp('Comp', 1)), step('Add Delay', 'a', null, sp('Delay', 2)), step('Add EQ', 'a', null, own)];
L.plugShift(t, 0, -1, own);                                    /* the EQ at place 1 was taken out (its Add undone) */
var out = S.history.map(function (e) { return e.ops[0].after.index; });
L.plugShift(t, 0, 1, own);                                     /* and put back (redo) */
var back = S.history.map(function (e) { return e.ops[0].after.index; });
var twin = sp('EQ', 0); S.history.push(step('Remove EQ', 'a', twin, null));
L.plugShift(t, 0, 1, own);                                     /* the step's own plug-in keeps its place, under either step */
print(JSON.stringify({ out: out, back: back, own: own.index, twin: twin.index }));
""")
        self.assertEqual(r["out"], [0, 1, 0])
        self.assertEqual(r["back"], [1, 2, 0])
        self.assertEqual((r["own"], r["twin"]), (0, 0))

    def test_every_change_of_the_chain_made_here_tells_the_undo_steps(self):
        live = (JS / "live.js").read_text(encoding="utf-8")
        self.assertIn("L.plugMoved(t, fromIx, toIx);", live)
        self.assertEqual(live.count("L.plugShift(t, "), 4)       # undo / redo put and take, a new plug-in, a removed one


if __name__ == "__main__":
    unittest.main()
