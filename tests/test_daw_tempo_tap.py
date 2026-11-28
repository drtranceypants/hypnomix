"""Transport bar tempo editing, meter editing, and tap tempo in HypnoMix Studio.

Page tests against the mock tempo engine (hypnomix/app/daw/js/mock.js) plus static checks of index.html,
transport.js, app.js, mcp.js, and daw.py."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def run_js(tc, snippet):
    """Run transport.js + mock.js in a minimal headless JS harness (node, else skip)."""
    node = shutil.which("node")
    if not node:
        tc.skipTest("node is not on PATH")
    util_src = read("js/util.js")
    mock_src = read("js/mock.js")
    transport_src = read("js/transport.js")
    harness = f"""
const listeners = {{}};
const elems = {{
  '#tempo': {{ textContent: '120.00' }},
  '#timeSig': {{ textContent: '4 / 4' }},
  '#btnTap': {{ classList: {{ _c: new Set(), add(x) {{ this._c.add(x); }}, remove(x) {{ this._c.delete(x); }} }} }},
}};
global.window = global;
global.document = {{
  documentElement: {{ dataset: {{}} }},
  querySelector: (s) => elems[s] || null,
  querySelectorAll: () => [],
  addEventListener: () => {{}},
}};
global.requestAnimationFrame = () => 0;
global.performance = global.performance || {{ now: () => Date.now() }};
global.HX = window.HX = {{}};
{util_src}
{mock_src}
const toasts = [], logs = [];
HX.S = {{ session: HX.makeMockSession(), launched: {{}}, scenes: [], ui: {{}}, history: [] }};
HX.beatsToSec = (b) => (b * 60) / HX.S.session.tempo;
HX.secToBeats = (s) => (s * HX.S.session.tempo) / 60;
HX.toast = (msg) => toasts.push(String(msg));
HX.log = (kind, msg) => logs.push([kind, String(msg)]);
HX.exportBusy = () => false;
HX.mcp = {{
  connected: false,
  tools: [],
  has(name) {{ return !this.tools.length || this.tools.includes(name); }},
  call() {{ return Promise.reject(new Error('not wired')); }},
}};
{transport_src}
(async () => {{
  {snippet}
}})().catch((e) => {{ console.error(e && e.stack || e); process.exit(1); }});
"""
    p = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=15)
    tc.assertEqual(p.returncode, 0, p.stderr or p.stdout)
    return json.loads(p.stdout.strip().splitlines()[-1])


class PageMarkup(unittest.TestCase):
    def test_transport_has_tempo_tap_and_meter_controls(self):
        html = read("index.html")
        for want in ('id="tempoField"', 'id="btnTap"', 'id="meterField"', 'id="tempo"', 'id="timeSig"'):
            self.assertIn(want, html)
        app_js = read("js/app.js")
        self.assertNotIn("change the tempo in the engine itself", app_js)
        self.assertIn("['Tap tempo', 'T']", app_js)
        self.assertIn("case k === 't' && !e.shiftKey:", app_js)

    def test_tempo_get_map_read_never_marks_session_unsaved(self):
        # Backend: daw.py READ_ONLY_TOOLS and _events
        self.assertIn("tempo_get_map", DW.READ_ONLY_TOOLS)
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "tempo_get_map", "arguments": {}}}).encode()
        self.assertEqual(DW._events(body), [])
        # Frontend: mcp.js READS regex matches tempo_get_map but not tempo_set_points / tempo_set_meter
        mcp_js = read("js/mcp.js")
        m = re.search(r"const READS = /([^/]+)/;", mcp_js)
        self.assertIsNotNone(m)
        pat = re.compile(m.group(1))
        self.assertIsNotNone(pat.search("tempo_get_map"))
        self.assertIsNone(pat.search("tempo_set_points"))
        self.assertIsNone(pat.search("tempo_set_meter"))


class TempoTapAndMeter(unittest.TestCase):
    def test_tap_sequence_at_500ms_gives_120_bpm_and_sends_one_call(self):
        r = run_js(self, """
const eng = HX.makeMockTempoEngine({ bpm: 92 });
HX.mcp.connected = true;
HX.mcp.tools = ['tempo_get_map', 'tempo_set_points', 'tempo_set_meter'];
HX.mcp.call = (name, args) => eng.call(name, args);
let live = [];
for (let i = 0; i < 5; i++) {
  live.push(HX.tempo.tap(1000 + i * 500));
}
const beforeFlush = eng.calls.filter(c => c.name === 'tempo_set_points').length;
const textBefore = elems['#tempo'].textContent;
await HX.tempo.flushTap();
const setCalls = eng.calls.filter(c => c.name === 'tempo_set_points');
console.log(JSON.stringify({ live, beforeFlush, textBefore, setCalls, bpm: HX.S.session.tempo }));
""")
        self.assertEqual(r["live"][0]["bpm"], None)
        self.assertEqual(r["live"][-1]["bpm"], 120)
        self.assertEqual(r["textBefore"], "120.00")
        self.assertEqual(r["beforeFlush"], 0)
        self.assertEqual(len(r["setCalls"]), 1)
        self.assertEqual(r["setCalls"][0]["args"], {"points": [{"bar": 1, "beat": 1, "bpm": 120}], "mode": "replace-all"})
        self.assertEqual(r["bpm"], 120)

    def test_tap_resets_after_2s_gap(self):
        r = run_js(self, """
HX.tempo.tap(1000);
HX.tempo.tap(1500); // 120 BPM
const afterGap1 = HX.tempo.tap(4000); // > 2000 ms gap -> resets
const afterGap2 = HX.tempo.tap(4600); // 600 ms -> 100 BPM
HX.tempo.resetTap();
console.log(JSON.stringify({ afterGap1, afterGap2 }));
""")
        self.assertEqual(r["afterGap1"], {"count": 1, "bpm": None})
        self.assertEqual(r["afterGap2"], {"count": 2, "bpm": 100})

    def test_single_tempo_edit_sends_one_replace_all(self):
        r = run_js(self, """
const eng = HX.makeMockTempoEngine({ bpm: 92 });
HX.mcp.connected = true;
HX.mcp.tools = ['tempo_get_map', 'tempo_set_points', 'tempo_set_meter'];
HX.mcp.call = (name, args) => eng.call(name, args);
const ok = await HX.tempo.setBpm('128.5');
const setCalls = eng.calls.filter(c => c.name === 'tempo_set_points');
console.log(JSON.stringify({ ok, setCalls, bpm: HX.S.session.tempo, display: elems['#tempo'].textContent }));
""")
        self.assertTrue(r["ok"])
        self.assertEqual(len(r["setCalls"]), 1)
        self.assertEqual(r["setCalls"][0]["args"], {"points": [{"bar": 1, "beat": 1, "bpm": 128.5}], "mode": "replace-all"})
        self.assertEqual(r["bpm"], 128.5)
        self.assertEqual(r["display"], "128.50")

    def test_multi_tempo_song_edits_only_playhead_bar_and_says_so(self):
        r = run_js(self, """
const eng = HX.makeMockTempoEngine({
  tempos: [
    { time: 0, bbt: { bar: 1, beat: 1 }, bpm: 100, bpmEnd: 100, ramped: false },
    { time: 8, bbt: { bar: 5, beat: 1 }, bpm: 120, bpmEnd: 120, ramped: false },
  ],
});
HX.mcp.connected = true;
HX.mcp.tools = ['tempo_get_map', 'tempo_set_points', 'tempo_set_meter'];
HX.mcp.call = (name, args) => eng.call(name, args);
HX.T.stopBeat = 16; // bar 5, beat 1 in 4/4
const ok = await HX.tempo.setBpm(132);
const setCalls = eng.calls.filter(c => c.name === 'tempo_set_points');
console.log(JSON.stringify({ ok, setCalls, toasts }));
""")
        self.assertTrue(r["ok"])
        self.assertEqual(len(r["setCalls"]), 1)
        self.assertEqual(r["setCalls"][0]["args"], {
            "points": [{"bar": 5, "beat": 1, "bpm": 132}],
            "mode": "replace-range",
            "start_bar": 5,
            "end_bar": 5,
        })
        self.assertTrue(any("bar 5" in t and "multiple tempo points" in t for t in r["toasts"]), r["toasts"])

    def test_meter_edit_sends_tempo_set_meter(self):
        r = run_js(self, """
const eng = HX.makeMockTempoEngine({ bpm: 120 });
HX.mcp.connected = true;
HX.mcp.tools = ['tempo_get_map', 'tempo_set_points', 'tempo_set_meter'];
HX.mcp.call = (name, args) => eng.call(name, args);
HX.T.stopBeat = 0; // bar 1
const ok1 = await HX.tempo.setMeter('3/4');
HX.T.stopBeat = 6; // in 3/4, bar length is 3 beats -> beat 6 is bar 3
const ok2 = await HX.tempo.setMeter('6 / 8');
const calls = eng.calls.filter(c => c.name === 'tempo_set_meter');
console.log(JSON.stringify({ ok1, ok2, calls, meter: HX.S.session.meter, display: elems['#timeSig'].textContent }));
""")
        self.assertTrue(r["ok1"])
        self.assertTrue(r["ok2"])
        self.assertEqual(len(r["calls"]), 2)
        self.assertEqual(r["calls"][0]["args"], {"bar": 1, "divisions_per_bar": 3, "note_value": 4})
        self.assertEqual(r["calls"][1]["args"], {"bar": 3, "divisions_per_bar": 6, "note_value": 8})
        self.assertEqual(r["meter"], [6, 8])
        self.assertEqual(r["display"], "6 / 8")

    def test_out_of_range_values_are_refused(self):
        r = run_js(self, """
const eng = HX.makeMockTempoEngine({ bpm: 120 });
HX.mcp.connected = true;
HX.mcp.tools = ['tempo_get_map', 'tempo_set_points', 'tempo_set_meter'];
HX.mcp.call = (name, args) => eng.call(name, args);
const res = {
  low: await HX.tempo.setBpm(19.99),
  zero: await HX.tempo.setBpm(0),
  high: await HX.tempo.setBpm(1000),
  nan: await HX.tempo.setBpm('fast'),
  badMeter1: await HX.tempo.setMeter('0/4'),
  badMeter2: await HX.tempo.setMeter('33/4'),
  badMeter3: await HX.tempo.setMeter('4/3'),
  badMeter4: await HX.tempo.setMeter('nope'),
};
console.log(JSON.stringify({ res, callCount: eng.calls.length, toasts }));
""")
        self.assertTrue(all(v is False for v in r["res"].values()), r["res"])
        self.assertEqual(r["callCount"], 0)
        self.assertGreaterEqual(len(r["toasts"]), 8)

    def test_demo_mode_keeps_local_tempo_without_mcp(self):
        r = run_js(self, """
HX.mcp.connected = false;
const ok = await HX.tempo.setBpm(110);
console.log(JSON.stringify({ ok, bpm: HX.S.session.tempo, display: elems['#tempo'].textContent, logs }));
""")
        self.assertTrue(r["ok"])
        self.assertEqual(r["bpm"], 110)
        self.assertEqual(r["display"], "110.00")
        self.assertTrue(any("110" in m for _, m in r["logs"]))


if __name__ == "__main__":
    unittest.main()
