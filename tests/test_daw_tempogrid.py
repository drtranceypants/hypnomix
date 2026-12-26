"""The DAW view's bar grid through the tempo map (js/tempogrid.js): with no map it is the old grid (bars every 4 beats
at 4/4, the meter otherwise); a tempo step moves the bars after it; a ramp spaces them as the map says; snapping and
the bar / beat readout follow the same map; the arrangement, the ruler and the tempo lane use it."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var HX = window.HX = { S: { session: { tempo: 120, sampleRate: 48000, meter: [4, 4] }, ui: { zoom: 20, scrollX: 0 } },
  on: function () {}, mcp: { connected: false, tools: [] } };
HX.beatsToSec = function (b) { return (b * 60) / HX.S.session.tempo; };
HX.secToBeats = function (s) { return (s * HX.S.session.tempo) / 60; };
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = (STANDINS + (DAW / "js" / "timemap.js").read_text(encoding="utf-8") + "\n"
           + (DAW / "js" / "tempogrid.js").read_text(encoding="utf-8") + "\n" + body)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


BARS = "function bars(a, b, z) { return HX.grid.lines(a, b, z).filter(function (g) { return g.kind === 'bar'; })" \
       ".map(function (g) { return [g.bar, Math.round(g.at * 1e6) / 1e6]; }); }\n"


class Wiring(unittest.TestCase):
    def test_loaded_after_store_and_used_by_the_view(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script src="(js/[^"]+)"', html)
        self.assertGreater(scripts.index("js/tempogrid.js"), scripts.index("js/store.js"))
        self.assertGreater(scripts.index("js/tempogrid.js"), scripts.index("js/timemap.js"))
        self.assertLess(scripts.index("js/tempogrid.js"), scripts.index("js/arrange.js"))
        arr = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        self.assertEqual(arr.count("HX.grid.lines("), 2)          # the grid and the bar ruler
        self.assertIn("HX.grid.snap(", arr)
        self.assertNotIn("b % 4 === 0", arr)
        self.assertIn("HX.grid.bbt(", (DAW / "js" / "util.js").read_text(encoding="utf-8"))
        auto = (DAW / "js" / "automation.js").read_text(encoding="utf-8")
        self.assertIn("HX.grid.set(r)", auto)
        self.assertIn("tm.bpmAt(", auto)
        self.assertNotIn("still assumes the session's first", auto)
        js = (DAW / "js" / "tempogrid.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        for line in js.splitlines():
            if "//" in line and "://" not in line:
                self.assertNotRegex(line.split("//", 1)[1], r"(;|\)\s*\{|=>)\s*$", line)


class Grid(unittest.TestCase):
    def test_no_map_is_the_old_grid(self):
        r = run_js(self, BARS + r"""
print(JSON.stringify({ bars: bars(0, 16, 20), bbt: [HX.grid.bbt(0), HX.grid.bbt(5.5), HX.grid.bbt(15.99)],
  snapBar: [HX.grid.snap(5.4, 4), HX.grid.snap(6.1, 4)], snapBeat: HX.grid.snap(5.6, 1), snapSix: HX.grid.snap(5.37, 0.25),
  beats: HX.grid.lines(0, 4, 20).filter(function (g) { return g.kind === 'beat'; }).length,
  farOut: HX.grid.lines(0, 400, 1).filter(function (g) { return g.kind === 'bar'; }).length }));
""")
        self.assertEqual(r["bars"], [[1, 0], [2, 4], [3, 8], [4, 12], [5, 16]])
        self.assertEqual(r["bbt"], ["1. 1. 1", "2. 2. 3", "4. 4. 4"])
        self.assertEqual(r["snapBar"], [4, 8])
        self.assertEqual(r["snapBeat"], 6)
        self.assertEqual(r["snapSix"], 5.25)
        self.assertEqual(r["beats"], 3)                    # 20 px a beat: beats drawn
        self.assertLessEqual(r["farOut"], 101 // 2 + 1)    # 4 px a bar: every 4th bar at most

    def test_meter_from_the_session(self):
        r = run_js(self, BARS + r"""
HX.S.session.meter = [6, 8];
print(JSON.stringify({ bars: bars(0, 9, 30), bbt: HX.grid.bbt(3.5) }));
""")
        self.assertEqual(r["bars"], [[1, 0], [2, 3], [3, 6], [4, 9]])
        self.assertEqual(r["bbt"], "2. 2. 1")

    def test_a_tempo_step_moves_the_bars_after_it(self):
        r = run_js(self, BARS + r"""
HX.grid.set({ tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, ramped: false }, { bbt: { bar: 3, beat: 1 }, bpm: 60, ramped: false }],
  meters: [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }] });
print(JSON.stringify({ bars: bars(0, 24, 20), bbt: HX.grid.bbt(12), snap: HX.grid.snap(13, 4), snapBeat: HX.grid.snap(13.1, 1) }));
""")
        # bars 1-2 at 120 (2 s a bar = 4 view beats); from bar 3 at 60 (4 s a bar = 8 view beats)
        self.assertEqual(r["bars"], [[1, 0], [2, 4], [3, 8], [4, 16], [5, 24]])
        self.assertEqual(r["bbt"], "3. 3. 1")
        self.assertEqual(r["snap"], 16)
        self.assertEqual(r["snapBeat"], 14)

    def test_a_ramp_spaces_the_bars_as_the_map_says(self):
        r = run_js(self, BARS + r"""
HX.grid.set({ tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, bpmEnd: 60, ramped: true }, { bbt: { bar: 3, beat: 1 }, bpm: 60, ramped: false }],
  meters: [] });
var tm = HX.grid.get();
print(JSON.stringify({ bars: bars(0, 40, 20), want: [0, 4, 8, 12].map(function (b) { return Math.round(HX.secToBeats(tm.beatToSec(b)) * 1e6) / 1e6; }) }));
""")
        at = [b[1] for b in r["bars"]]
        self.assertEqual(at[:4], r["want"][:4])
        gaps = [b - a for a, b in zip(at, at[1:])]
        self.assertLess(gaps[0], gaps[1])                  # slowing down: bar 2 is longer than bar 1
        self.assertAlmostEqual(gaps[2], 8, places=6)       # then a steady 60
        self.assertGreater(at[1], 4)                       # slower than 120 already in bar 1

    def test_another_time_signature_leaves_every_beat_on_the_music(self):
        """points for the engine, which holds a tempo change at its bar number: 4 / 4 turned into 3 / 4 and 6 / 8"""
        r = run_js(self, r"""
var one = [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }];
var pick = [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 2, noteValue: 4 }, { bbt: { bar: 2, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }];
var step = [{ bbt: { bar: 1, beat: 1 }, bpm: 96, ramped: false }, { bbt: { bar: 3, beat: 1 }, bpm: 120, ramped: false }, { bbt: { bar: 5, beat: 2 }, bpm: 100, ramped: false }];
var ramp = [{ bbt: { bar: 1, beat: 1 }, bpm: 120, bpmEnd: 60, ramped: true }, { bbt: { bar: 3, beat: 1 }, bpm: 60, ramped: false }];
function check(tempos, meters, to) {
  HX.grid.set({ tempos: tempos, meters: meters });
  var old = HX.grid.get(), pts = HX.grid.pointsIn(to), worst = 0;
  var now = HX.timemap({ tempos: pts.map(function (p) { return { bbt: { bar: p.bar, beat: p.beat }, bpm: p.bpm }; }),
    meters: to.map(function (m) { return { bar: m.bar, divisionsPerBar: m.divisions_per_bar, noteValue: m.note_value }; }) }, 48000);
  for (var q = 0; q <= 40; q++) worst = Math.max(worst, Math.abs(now.beatToSec(q) - old.beatToSec(q)));
  return { pts: pts, worst: worst };
}
print(JSON.stringify({ step: check(step, one, [{ bar: 1, divisions_per_bar: 3, note_value: 4 }]),
  six: check(step, one, [{ bar: 1, divisions_per_bar: 6, note_value: 8 }]),
  pickup: check(step, pick, [{ bar: 1, divisions_per_bar: 2, note_value: 4 }, { bar: 2, divisions_per_bar: 3, note_value: 4 }]),
  ramp: check(ramp, one, [{ bar: 1, divisions_per_bar: 3, note_value: 4 }]),
  plain: check([step[0]], one, [{ bar: 1, divisions_per_bar: 3, note_value: 4 }]).pts }));
""")
        self.assertEqual([(p["bar"], p["beat"], p["bpm"]) for p in r["step"]["pts"]], [(1, 1, 96), (3, 3, 120), (6, 3, 100)])
        for k in ("step", "six", "pickup", "ramp"):
            with self.subTest(k):
                self.assertLess(r[k]["worst"], 0.002)
        self.assertEqual([(p["bar"], p["beat"], p["bpm"]) for p in r["plain"]], [(1, 1, 96)])

    def test_chords_lie_on_the_bars_of_a_song_whose_tempo_changes(self):
        """the Chord Track's own part (js/chord_track.js): half a bar of lead-in, then 120, and 60 from bar 3"""
        src = (DAW / "js" / "chord_track.js").read_text(encoding="utf-8")
        part = src.split("/* \u2500\u2500 the music's beats", 1)[1].split("/* \u2500\u2500 geometry", 1)[0]
        self.assertIn("edges: edges ? edges.map(", src)             # detection listens there
        self.assertIn("chords: asCounted(CT.chords), bpm:", src)    # and MIDI counts the same beats
        r = run_js(self, "/* " + part + r"""
HX.grid.set({ tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, ramped: false }, { bbt: { bar: 3, beat: 1 }, bpm: 60, ramped: false }],
  meters: [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 2, noteValue: 4 }, { bbt: { bar: 2, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }] });
var laid = asLaidOut([{ start_beat: 0, duration_beats: 4 }, { start_beat: 4, duration_beats: 4 }], firstBar());
var out = { listen: listenAt(0, 14), laid: laid, counted: asCounted(laid) };
HX.grid.set({ tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, ramped: false }], meters: [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 3, noteValue: 4 }] });
out.three = listenAt(1, 10);
HX.grid.set(null); out.plain = listenAt(0, 8);
print(JSON.stringify(out));
""")
        # view beats are half seconds here: bar 2 from 2 to 6, bar 3 from 6 to 14
        self.assertEqual([round(x, 6) for x in r["listen"]], [0, 2, 4, 6, 10, 14])
        self.assertEqual([(c["start_beat"], c["duration_beats"]) for c in r["laid"]], [(2, 4), (6, 8)])
        self.assertEqual([(c["start_beat"], c["duration_beats"]) for c in r["counted"]], [(2, 4), (6, 4)])
        self.assertEqual(r["three"], [1, 3, 6, 9, 10])              # 3/4: whole bars
        self.assertEqual(r["plain"], [0, 2, 4, 6, 8])               # as it always was

    def test_offline_load_keeps_the_session_tempo(self):
        r = run_js(self, BARS + r"""
HX.grid.set({ tempos: [{ beat: 0, bpm: 90 }] });
HX.grid.load().then(function () { print(JSON.stringify({ map: HX.grid.map, bars: bars(0, 8, 20) })); });
""")
        self.assertIsNone(r["map"])
        self.assertEqual(r["bars"], [[1, 0], [2, 4], [3, 8]])


if __name__ == "__main__":
    unittest.main()
