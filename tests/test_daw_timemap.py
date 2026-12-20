"""The DAW view's tempo-map time helper (js/timemap.js): constant tempos, steps, linear-in-beats ramps
(compared against hypnomix.project.ardour_automation.seconds to 1e-6 s), meter changes, empty map fallback,
and beat <-> second round trips."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.project import ardour_automation as AA
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var HX = window.HX = { S: { session: { tempo: 120, sampleRate: 48000 } } };
"""


def run_js(case, body):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    src = STANDINS + (DAW / "js" / "timemap.js").read_text(encoding="utf-8") + "\n" + body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class Wiring(unittest.TestCase):
    def test_loaded_by_index_and_clean_csp(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script src="(js/[^"]+)"', html)
        self.assertIn("js/timemap.js", scripts)
        self.assertGreater(scripts.index("js/timemap.js"), scripts.index("js/util.js"))
        js = (DAW / "js" / "timemap.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js)
        self.assertIsNone(re.search(r"""['"<]\s*\w*\s+on[a-z]+=["']""", js))
        for line in js.splitlines():
            if "//" in line and "://" not in line:
                self.assertNotRegex(line.split("//", 1)[1], r"(;|\)\s*\{|=>)\s*$", line)


class TimeMap(unittest.TestCase):
    def test_constant_120_and_round_trips(self):
        r = run_js(self, r"""
var tm = HX.timemap({ tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, bpmEnd: 120, ramped: false }],
  meters: [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }] }, 48000);
var beats = [0, 1, 4, 16, 33.5];
var secs = beats.map(tm.beatToSec);
var back = secs.map(tm.secToBeat);
var grid = tm.gridLines(0, 8, 20);
print(JSON.stringify({ secs: secs, back: back, bpm: tm.bpmAt(10), bar5: tm.barToBeat(5),
  beat16: tm.beatToBar(16), gridCount: grid.length, barKinds: grid.filter(function (g) { return g.kind === 'bar'; }).length }));
""")
        self.assertEqual(r["secs"], [0, 0.5, 2, 8, 16.75])
        for a, b in zip([0, 1, 4, 16, 33.5], r["back"]):
            self.assertAlmostEqual(a, b, places=9)
        self.assertEqual(r["bpm"], 120)
        self.assertEqual(r["bar5"], 16)
        self.assertEqual(r["beat16"], 5)
        self.assertEqual(r["barKinds"], 3)

    def test_step_100_to_140_at_bar_5(self):
        r = run_js(self, r"""
var tm = HX.timemap({
  tempos: [
    { bbt: { bar: 1, beat: 1 }, bpm: 100, bpmEnd: 100, ramped: false },
    { bbt: { bar: 5, beat: 1 }, bpm: 140, bpmEnd: 140, ramped: false }
  ],
  meters: [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }]
}, 48000);
var beats = [0, 8, 16, 20, 32];
var secs = beats.map(tm.beatToSec);
var back = secs.map(tm.secToBeat);
print(JSON.stringify({ secs: secs, back: back, bpmBefore: tm.bpmAt(15.9), bpmAt5: tm.bpmAt(16), bpmAfter: tm.bpmAt(24) }));
""")
        pts = [{"beat": 0, "bpm": 100.0, "bpm_end": 100.0}, {"beat": 16, "bpm": 140.0, "bpm_end": 140.0}]
        want = AA.seconds(pts, [0, 8, 16, 20, 32])
        for got, exp in zip(r["secs"], want):
            self.assertAlmostEqual(got, exp, delta=1e-6)
        for a, b in zip([0, 8, 16, 20, 32], r["back"]):
            self.assertAlmostEqual(a, b, places=9)
        self.assertEqual(r["bpmBefore"], 100)
        self.assertEqual(r["bpmAt5"], 140)
        self.assertEqual(r["bpmAfter"], 140)

    def test_ramp_100_to_140_over_16_beats_matches_python(self):
        beats = [0, 1, 4, 8, 12, 16, 20, 32]
        r = run_js(self, r"""
var tm = HX.timemap({
  tempos: [
    { bbt: { bar: 1, beat: 1 }, bpm: 100, bpmEnd: 140, ramped: true },
    { bbt: { bar: 5, beat: 1 }, bpm: 140, bpmEnd: 140, ramped: false }
  ],
  meters: [{ bbt: { bar: 1, beat: 1 }, divisionsPerBar: 4, noteValue: 4 }]
}, 48000);
var beats = [0, 1, 4, 8, 12, 16, 20, 32];
var secs = beats.map(tm.beatToSec);
var back = secs.map(tm.secToBeat);
print(JSON.stringify({ secs: secs, back: back, bpmMid: tm.bpmAt(8), bpmEnd: tm.bpmAt(16) }));
""")
        pts = [{"beat": 0, "bpm": 100.0, "bpm_end": 140.0}, {"beat": 16, "bpm": 140.0, "bpm_end": 140.0}]
        want = AA.seconds(pts, beats)
        for got, exp in zip(r["secs"], want):
            self.assertAlmostEqual(got, exp, delta=1e-6)
        for a, b in zip(beats, r["back"]):
            self.assertAlmostEqual(a, b, places=9)
        self.assertAlmostEqual(r["bpmMid"], 120.0, places=9)
        self.assertAlmostEqual(r["bpmEnd"], 140.0, places=9)

    def test_meter_change_4_4_to_6_8(self):
        r = run_js(self, r"""
var tm = HX.timemap({
  tempos: [{ bbt: { bar: 1, beat: 1 }, bpm: 120, bpmEnd: 120, ramped: false }],
  meters: [
    { bbt: { bar: 1, beat: 1 }, divisionsPerBar: 4, noteValue: 4 },
    { bbt: { bar: 5, beat: 1 }, divisionsPerBar: 6, noteValue: 8 }
  ]
}, 48000);
var bars = [1, 2, 5, 6, 7];
var beats = bars.map(tm.barToBeat);
var backBars = beats.map(tm.beatToBar);
var grid = tm.gridLines(12, 22, 40);
var barBeats = grid.filter(function (g) { return g.kind === 'bar'; }).map(function (g) { return g.beat; });
var bar6Beats = grid.filter(function (g) { return g.bar === 5 && g.kind === 'beat'; }).length;
print(JSON.stringify({ beats: beats, backBars: backBars, barBeats: barBeats, bar5SubDivs: bar6Beats }));
""")
        # 4/4 for bars 1-4 (4 quarters/bar -> bar 5 at beat 16), then 6/8 (3 quarters/bar -> bar 6 at 19, bar 7 at 22)
        self.assertEqual(r["beats"], [0, 4, 16, 19, 22])
        self.assertEqual(r["backBars"], [1, 2, 5, 6, 7])
        self.assertEqual(r["barBeats"], [12, 16, 19, 22])
        # in 6/8 there are 5 non-downbeat eighth-note divisions per bar
        self.assertEqual(r["bar5SubDivs"], 5)

    def test_empty_map_fallback(self):
        r = run_js(self, r"""
var tm1 = HX.timemap(null);
var tm2 = HX.timemap({ tempos: [], meters: [] });
print(JSON.stringify({
  s1: tm1.beatToSec(4), b1: tm1.secToBeat(2), bpm1: tm1.bpmAt(10), bar1: tm1.barToBeat(3),
  s2: tm2.beatToSec(4), b2: tm2.secToBeat(2), bpm2: tm2.bpmAt(10),
  open: tm1.gridLines(0, Infinity, 20).length, back: tm1.gridLines(8, 4, 20).length
}));
""")
        self.assertEqual(r["s1"], 2)
        self.assertEqual(r["b1"], 4)
        self.assertEqual(r["bpm1"], 120)
        self.assertEqual(r["bar1"], 8)
        self.assertEqual(r["s2"], 2)
        self.assertEqual(r["b2"], 4)
        self.assertEqual(r["bpm2"], 120)
        self.assertEqual(r["open"], 0)
        self.assertEqual(r["back"], 0)


if __name__ == "__main__":
    unittest.main()
