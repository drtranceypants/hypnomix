"""Unit tests for HypnoMix Studio's Low-Latency Monitoring Mode (js/low_latency.js)."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
LOW_LATENCY_JS = str(ROOT / "js/low_latency.js")


def _run_node(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(20),
    )
    if res.returncode != 0:
        raise AssertionError(
            f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return json.loads(res.stdout.strip())


def _harness(body: str, pre_storage: dict | None = None) -> str:
    storage_json = json.dumps(pre_storage or {})
    js_path = json.dumps(LOW_LATENCY_JS)
    return f"""
const fs = require('fs');

global.window = global;
const storageMap = Object.assign({{}}, {storage_json});
global.localStorage = {{
  getItem(k) {{ return Object.prototype.hasOwnProperty.call(storageMap, k) ? storageMap[k] : null; }},
  setItem(k, v) {{ storageMap[k] = String(v); }},
  removeItem(k) {{ delete storageMap[k]; }},
}};

function makeClassList() {{
  const set = new Set();
  return {{
    add(...xs) {{ xs.forEach((x) => set.add(x)); }},
    remove(...xs) {{ xs.forEach((x) => set.delete(x)); }},
    contains(x) {{ return set.has(x); }},
    toggle(x, force) {{
      const on = force === undefined ? !set.has(x) : !!force;
      if (on) set.add(x); else set.delete(x);
      return on;
    }},
    toArray() {{ return Array.from(set); }},
  }};
}}

function makeEl(tag, id) {{
  const attrs = {{}};
  const listeners = {{}};
  const el = {{
    tagName: (tag || 'DIV').toUpperCase(),
    id: id || '',
    textContent: '',
    title: '',
    classList: makeClassList(),
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    getAttribute(k) {{ return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    click() {{ (listeners.click || []).forEach((fn) => fn({{ preventDefault() {{}} }})); }},
    _attrs: attrs,
  }};
  return el;
}}

const btnLowLatency = makeEl('button', 'btnLowLatency');
btnLowLatency.textContent = 'LL';

global.document = {{
  readyState: 'complete',
  addEventListener() {{}},
  createElement(tag) {{ return makeEl(tag, ''); }},
  querySelector(sel) {{ return sel === '#btnLowLatency' ? btnLowLatency : null; }},
}};

const subs = {{}};
const emitted = [];
const toasts = [];
const logs = [];
const mcpCalls = [];
let commitCalls = 0;
let editCalls = 0;
const touched = [];

const session = {{
  sampleRate: 48000,
  tracks: [],
  returns: [],
  master: null,
}};

global.HX = {{
  S: {{
    session,
    ui: {{ trackId: null }},
    history: [],
    future: [],
  }},
  allTracks() {{
    return [...session.tracks, ...session.returns, session.master].filter(Boolean);
  }},
  track(id) {{
    return global.HX.allTracks().find((t) => t.id === id);
  }},
  $(sel) {{
    return sel === '#btnLowLatency' ? btnLowLatency : null;
  }},
  on(ev, fn) {{
    (subs[ev] = subs[ev] || []).push(fn);
    return () => {{ subs[ev] = (subs[ev] || []).filter((f) => f !== fn); }};
  }},
  emit(ev, data) {{
    emitted.push({{ ev, data }});
    (subs[ev] || []).forEach((fn) => fn(data));
  }},
  toast(msg) {{ toasts.push(String(msg)); }},
  log(src, msg) {{ logs.push({{ src, msg }}); }},
  commit() {{ commitCalls++; return Promise.resolve(); }},
  edit() {{ editCalls++; return Promise.resolve(); }},
  liveEngine: {{
    touch(id) {{ touched.push(id); }},
  }},
  mcp: {{
    connected: false,
    tools: ['engine_get_latency', 'track_get_latency', 'plugin_set_enabled'],
    has(name) {{ return this.tools.includes(name); }},
    _handlers: {{}},
    async call(name, args) {{
      mcpCalls.push({{ name, args: JSON.parse(JSON.stringify(args || {{}})) }});
      if (this._handlers[name]) return this._handlers[name](args || {{}});
      return {{}};
    }},
  }},
}};

eval(fs.readFileSync({js_path}, 'utf8'));

(async () => {{
{body}
}})().catch((err) => {{
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
}});
"""


class TestLowLatencyHeuristicsAndDetection(unittest.TestCase):
    def test_heuristic_estimates_known_heavy_and_light_plugins(self):
        out = _run_node(
            _harness(
                """
const LL = HX.lowLatency;
const cases = {
  masterSuite: LL.estimatePluginLatencyMs({ name: 'Master Suite' }),
  linearEq: LL.estimatePluginLatencyMs({ name: 'Linear Phase EQ' }),
  maximizer: LL.estimatePluginLatencyMs({ name: 'Studio Maximizer' }),
  masterBus: LL.estimatePluginLatencyMs({ name: 'Master Bus Processor' }),
  multibandDyn: LL.estimatePluginLatencyMs({ name: 'Multiband Dynamics' }),
  sculptor: LL.estimatePluginLatencyMs({ name: 'Mix Sculptor' }),
  vocalSuite: LL.estimatePluginLatencyMs({ name: 'Vocal Suite' }),
  spectral: LL.estimatePluginLatencyMs({ name: 'Spectral Repair' }),
  denoise: LL.estimatePluginLatencyMs({ name: 'Voice De-noise' }),
  repair: LL.estimatePluginLatencyMs({ name: 'Audio Repair' }),
  resonance: LL.estimatePluginLatencyMs({ name: 'Resonance Suppressor' }),
  pitchCorrect: LL.estimatePluginLatencyMs({ name: 'Pitch Correct' }),
  pitch: LL.estimatePluginLatencyMs({ name: 'Pitch Shifter' }),
  convolve: LL.estimatePluginLatencyMs({ name: 'Convolution Reverb' }),
  irReverb: LL.estimatePluginLatencyMs({ name: 'IR Reverb' }),
  truePeakLim: LL.estimatePluginLatencyMs({ name: 'True Peak Limiter' }),
  limiter: LL.estimatePluginLatencyMs({ name: 'Brickwall Limiter' }),
  lookahead: LL.estimatePluginLatencyMs({ name: 'Lookahead Comp' }),
  deess: LL.estimatePluginLatencyMs({ name: 'Vocal De-Esser' }),
  entrancer: LL.estimatePluginLatencyMs({ name: 'HypnoMix Entrancer' }),
  comp: LL.estimatePluginLatencyMs({ name: 'Glue Compressor' }),
  eq: LL.estimatePluginLatencyMs({ name: 'Channel EQ' }),
  gain: LL.estimatePluginLatencyMs({ name: 'Utility Gain' }),
};
console.log(JSON.stringify(cases));
"""
            )
        )
        self.assertAlmostEqual(out["masterSuite"], 42.7, places=1)
        self.assertAlmostEqual(out["linearEq"], 24.0, places=1)
        self.assertAlmostEqual(out["maximizer"], 24.0, places=1)
        self.assertAlmostEqual(out["masterBus"], 24.0, places=1)
        self.assertAlmostEqual(out["multibandDyn"], 24.0, places=1)
        self.assertAlmostEqual(out["sculptor"], 24.0, places=1)
        self.assertAlmostEqual(out["vocalSuite"], 24.0, places=1)
        self.assertAlmostEqual(out["spectral"], 18.0, places=1)
        self.assertAlmostEqual(out["denoise"], 18.0, places=1)
        self.assertAlmostEqual(out["repair"], 18.0, places=1)
        self.assertAlmostEqual(out["resonance"], 18.0, places=1)
        self.assertAlmostEqual(out["pitchCorrect"], 18.0, places=1)
        self.assertAlmostEqual(out["pitch"], 18.0, places=1)
        self.assertAlmostEqual(out["convolve"], 16.0, places=1)
        self.assertAlmostEqual(out["irReverb"], 16.0, places=1)
        self.assertAlmostEqual(out["truePeakLim"], 12.0, places=1)
        self.assertAlmostEqual(out["limiter"], 12.0, places=1)
        self.assertAlmostEqual(out["lookahead"], 12.0, places=1)
        self.assertAlmostEqual(out["deess"], 12.0, places=1)
        self.assertAlmostEqual(out["entrancer"], 6.0, places=1)
        self.assertLessEqual(out["comp"], 1.5)
        self.assertEqual(out["eq"], 0.0)
        self.assertEqual(out["gain"], 0.0)

    def test_real_engine_latency_overrides_heuristic_and_parses_flexible_fields(self):
        out = _run_node(
            _harness(
                """
session.tracks = [
  {
    id: 't1', name: 'Lead Vocal', arm: true, real: true,
    devices: [
      { id: 'p0', index: 0, name: 'Master Suite Zero-Latency', on: true, real: true },
      { id: 'p1', index: 1, name: 'Custom Mystery Box', on: true, real: true },
    ],
  },
];
session.master = {
  id: 'master', name: 'Master', isMaster: true, real: true,
  devices: [
    { id: 'm0', index: 0, name: 'Master Limiter', on: true, real: true },
  ],
};

HX.mcp.connected = true;
HX.mcp._handlers.engine_get_latency = () => ({
  input_samples: 128,
  output_samples: 128,
  worst_track_latency: 1440,
  buffer_size: 128,
  sample_rate: 48000,
});
HX.mcp._handlers.track_get_latency = ({ track_id }) => {
  if (track_id === 't1') {
    return {
      latency_samples: 1440,
      plugins: [
        { index: 0, name: 'Master Suite Zero-Latency', latency_samples: 0 },
        { index: 1, name: 'Custom Mystery Box', samples: 1440 },
      ],
    };
  }
  return {
    ms: 20.0,
    plugins: [
      { index: 0, name: 'Master Limiter', ms: 20.0 },
    ],
  };
};

await HX.lowLatency.refreshLatency();
const t1 = session.tracks[0];
const m = session.master;
console.log(JSON.stringify({
  engine: HX.lowLatency.state.engineLatency,
  d0: HX.lowLatency.getDeviceLatencyInfo(t1, t1.devices[0], 0),
  d1: HX.lowLatency.getDeviceLatencyInfo(t1, t1.devices[1], 1),
  m0: HX.lowLatency.getDeviceLatencyInfo(m, m.devices[0], 0),
  t1Lat: HX.lowLatency.getTrackLatency(t1),
  mLat: HX.lowLatency.getTrackLatency(m),
}));
"""
            )
        )
        self.assertEqual(out["engine"]["inputSamples"], 128)
        self.assertEqual(out["engine"]["outputSamples"], 128)
        self.assertEqual(out["engine"]["pdcSamples"], 1440)
        self.assertEqual(out["engine"]["bufferSize"], 128)
        self.assertEqual(out["engine"]["sampleRate"], 48000)
        self.assertAlmostEqual(out["engine"]["totalMs"], 35.3, places=1)
        # Real 0 ms overrides Master Suite 42.7 ms heuristic!
        self.assertEqual(out["d0"]["ms"], 0)
        self.assertEqual(out["d0"]["source"], "engine")
        # Real 1440 samples @ 48kHz = 30.0 ms overrides 0 ms heuristic!
        self.assertAlmostEqual(out["d1"]["ms"], 30.0, places=1)
        self.assertEqual(out["d1"]["source"], "engine")
        # Real 20.0 ms overrides Master Limiter 24.0 ms heuristic!
        self.assertAlmostEqual(out["m0"]["ms"], 20.0, places=1)
        self.assertEqual(out["m0"]["source"], "engine")
        self.assertAlmostEqual(out["t1Lat"]["ms"], 30.0, places=1)
        self.assertAlmostEqual(out["mLat"]["ms"], 20.0, places=1)


class TestLowLatencyBypassRestoreAndIsolation(unittest.TestCase):
    def test_bypass_only_heavy_on_armed_and_master_and_exact_restore(self):
        out = _run_node(
            _harness(
                """
session.tracks = [
  {
    id: 't1', name: 'Vocal', arm: true, real: true,
    devices: [
      { id: 'v0', index: 0, name: 'Channel EQ', on: true, enabled: true, real: true },
      { id: 'v1', index: 1, name: 'Pitch Correct', on: true, enabled: true, real: true },
      { id: 'v2', index: 2, name: 'Already Off Master Suite', on: false, enabled: false, real: true },
    ],
  },
  {
    id: 't2', name: 'Synth', arm: false, real: true,
    devices: [
      { id: 's0', index: 0, name: 'IR Reverb', on: true, enabled: true, real: true },
    ],
  },
  {
    id: 't3', name: 'Guitar', arm: false, monitor: 'input', real: true,
    devices: [
      { id: 'g0', index: 0, name: 'Linear Phase EQ', on: true, enabled: true, real: true },
    ],
  },
];
session.master = {
  id: 'master', name: 'Master', isMaster: true, real: true,
  devices: [
    { id: 'm0', index: 0, name: 'Glue Compressor', on: true, enabled: true, real: true },
    { id: 'm1', index: 1, name: 'Master Suite', on: true, enabled: true, real: true },
  ],
};

HX.mcp.connected = true;
HX.mcp._handlers.engine_get_latency = () => ({ input_samples: 64, output_samples: 64, buffer_size: 64, sample_rate: 48000 });
HX.mcp._handlers.track_get_latency = () => null; // exercise heuristic fallback even when connected

const onSummary = await HX.lowLatency.setEnabled(true);
const afterOn = {
  summary: onSummary,
  v0: { on: session.tracks[0].devices[0].on, enabled: session.tracks[0].devices[0].enabled, ll: !!session.tracks[0].devices[0]._llBypassed },
  v1: { on: session.tracks[0].devices[1].on, enabled: session.tracks[0].devices[1].enabled, ll: !!session.tracks[0].devices[1]._llBypassed },
  v2: { on: session.tracks[0].devices[2].on, enabled: session.tracks[0].devices[2].enabled, ll: !!session.tracks[0].devices[2]._llBypassed },
  s0: { on: session.tracks[1].devices[0].on, enabled: session.tracks[1].devices[0].enabled, ll: !!session.tracks[1].devices[0]._llBypassed },
  g0: { on: session.tracks[2].devices[0].on, enabled: session.tracks[2].devices[0].enabled, ll: !!session.tracks[2].devices[0]._llBypassed },
  m0: { on: session.master.devices[0].on, enabled: session.master.devices[0].enabled, ll: !!session.master.devices[0]._llBypassed },
  m1: { on: session.master.devices[1].on, enabled: session.master.devices[1].enabled, ll: !!session.master.devices[1]._llBypassed },
  btnText: btnLowLatency.textContent,
  btnTitle: btnLowLatency.title,
  btnOn: btnLowLatency.classList.contains('on'),
  btnAria: btnLowLatency.getAttribute('aria-pressed'),
  pluginCallsOn: mcpCalls.filter((c) => c.name === 'plugin_set_enabled'),
};

const offSummary = await HX.lowLatency.setEnabled(false);
const afterOff = {
  summary: offSummary,
  v0: { on: session.tracks[0].devices[0].on, enabled: session.tracks[0].devices[0].enabled, ll: !!session.tracks[0].devices[0]._llBypassed },
  v1: { on: session.tracks[0].devices[1].on, enabled: session.tracks[0].devices[1].enabled, ll: !!session.tracks[0].devices[1]._llBypassed },
  v2: { on: session.tracks[0].devices[2].on, enabled: session.tracks[0].devices[2].enabled, ll: !!session.tracks[0].devices[2]._llBypassed },
  g0: { on: session.tracks[2].devices[0].on, enabled: session.tracks[2].devices[0].enabled, ll: !!session.tracks[2].devices[0]._llBypassed },
  m1: { on: session.master.devices[1].on, enabled: session.master.devices[1].enabled, ll: !!session.master.devices[1]._llBypassed },
  btnText: btnLowLatency.textContent,
  btnTitle: btnLowLatency.title,
  btnOn: btnLowLatency.classList.contains('on'),
  btnAria: btnLowLatency.getAttribute('aria-pressed'),
  pluginCallsAll: mcpCalls.filter((c) => c.name === 'plugin_set_enabled'),
  historyLen: HX.S.history.length,
  futureLen: HX.S.future.length,
  commitCalls,
  editCalls,
  toasts,
  emittedEvents: emitted.map((e) => e.ev),
};

console.log(JSON.stringify({ afterOn, afterOff }));
"""
            )
        )
        on = out["afterOn"]
        # Channel EQ (0ms) stays ON; Pitch Correct (18ms) bypassed; Already-Off Master Suite untouched
        self.assertTrue(on["v0"]["on"])
        self.assertFalse(on["v0"]["ll"])
        self.assertFalse(on["v1"]["on"])
        self.assertFalse(on["v1"]["enabled"])
        self.assertTrue(on["v1"]["ll"])
        self.assertFalse(on["v2"]["on"])
        self.assertFalse(on["v2"]["ll"])
        # Unarmed Synth untouched
        self.assertTrue(on["s0"]["on"])
        self.assertFalse(on["s0"]["ll"])
        # Input-monitored Guitar Linear Phase EQ (24ms) bypassed
        self.assertFalse(on["g0"]["on"])
        self.assertTrue(on["g0"]["ll"])
        # Master Glue Comp (1.2ms) stays ON; Master Suite (42.7ms) bypassed
        self.assertTrue(on["m0"]["on"])
        self.assertFalse(on["m1"]["on"])
        self.assertTrue(on["m1"]["ll"])

        # Summary & button
        self.assertEqual(on["summary"]["bypassedCount"], 3)
        self.assertAlmostEqual(on["summary"]["savedMs"], 18.0 + 24.0 + 42.7, places=1)
        self.assertTrue(on["btnOn"])
        self.assertEqual(on["btnAria"], "true")
        self.assertEqual(on["btnText"], "LL")
        self.assertIn("(-85ms)", on["btnTitle"])

        # Exactly 3 plugin_set_enabled(false) calls on ON
        self.assertEqual(len(on["pluginCallsOn"]), 3)
        self.assertTrue(all(c["args"]["enabled"] is False for c in on["pluginCallsOn"]))

        # Exact restoration on OFF
        off = out["afterOff"]
        self.assertFalse(off["summary"]["enabled"])
        self.assertEqual(off["summary"]["bypassedCount"], 0)
        self.assertEqual(off["summary"]["savedMs"], 0)
        self.assertTrue(off["v1"]["on"])
        self.assertTrue(off["v1"]["enabled"])
        self.assertFalse(off["v1"]["ll"])
        # Already-disabled plugin MUST remain disabled!
        self.assertFalse(off["v2"]["on"])
        self.assertFalse(off["v2"]["enabled"])
        self.assertFalse(off["v2"]["ll"])
        self.assertTrue(off["g0"]["on"])
        self.assertTrue(off["m1"]["on"])
        self.assertFalse(off["btnOn"])
        self.assertEqual(off["btnAria"], "false")
        self.assertEqual(off["btnText"], "LL")

        # Total 6 MCP calls (3 bypass + 3 restore); already-disabled v2 never touched
        self.assertEqual(len(off["pluginCallsAll"]), 6)
        touched_keys = [(c["args"]["id"], c["args"]["pluginIndex"]) for c in off["pluginCallsAll"]]
        self.assertNotIn(("t1", 2), touched_keys)

        # Zero Undo stack pollution!
        self.assertEqual(off["historyLen"], 0)
        self.assertEqual(off["futureLen"], 0)
        self.assertEqual(off["commitCalls"], 0)
        self.assertEqual(off["editCalls"], 0)
        self.assertIn("low-latency", off["emittedEvents"])
        self.assertIn("devices", off["emittedEvents"])
        self.assertIn("session-light", off["emittedEvents"])
        self.assertTrue(any("Low-Latency Mode ON" in t and "84.7 ms" in t for t in off["toasts"]))
        self.assertTrue(any("Low-Latency Mode OFF" in t and "restored 3" in t for t in off["toasts"]))

    def test_fallback_to_selected_track_plus_master_when_no_track_armed(self):
        out = _run_node(
            _harness(
                """
session.tracks = [
  { id: 't1', name: 'Vox', arm: false, devices: [{ id: 'd1', name: 'Pitch Correct', on: true }] },
  { id: 't2', name: 'Pads', arm: false, devices: [{ id: 'd2', name: 'Convolution Reverb', on: true }] },
];
session.master = {
  id: 'master', name: 'Master', isMaster: true,
  devices: [{ id: 'dm', name: 'Master Suite', on: true }],
};
HX.S.ui.trackId = 't1';

const summary = await HX.lowLatency.toggle();
console.log(JSON.stringify({
  summary,
  t1On: session.tracks[0].devices[0].on,
  t2On: session.tracks[1].devices[0].on,
  mOn: session.master.devices[0].on,
}));
"""
            )
        )
        self.assertTrue(out["summary"]["enabled"])
        self.assertEqual(out["summary"]["bypassedCount"], 2)
        self.assertAlmostEqual(out["summary"]["savedMs"], 18.0 + 42.7, places=1)
        self.assertFalse(out["t1On"])
        self.assertTrue(out["t2On"])
        self.assertFalse(out["mOn"])

    def test_track_level_real_latency_without_per_plugin_breakdown(self):
        out = _run_node(
            _harness(
                """
session.tracks = [
  {
    id: 't1', name: 'Guitar', arm: true, real: true,
    devices: [
      { id: 'u0', index: 0, name: 'Vendor Mystery A', on: true, real: true },
      { id: 'u1', index: 1, name: 'Vendor Mystery B', on: true, real: true },
    ],
  },
];
HX.mcp.connected = true;
HX.mcp._handlers.engine_get_latency = () => ({ sample_rate: 48000 });
HX.mcp._handlers.track_get_latency = () => ({ latency_samples: 1920 }); // 40.0 ms, no plugins array

const summary = await HX.lowLatency.setEnabled(true);
console.log(JSON.stringify({
  summary,
  u0On: session.tracks[0].devices[0].on,
  u1On: session.tracks[0].devices[1].on,
}));
"""
            )
        )
        self.assertEqual(out["summary"]["bypassedCount"], 2)
        # Split accurately across the two plugins without double-counting 40.0 ms
        self.assertAlmostEqual(out["summary"]["savedMs"], 40.0, places=1)
        self.assertFalse(out["u0On"])
        self.assertFalse(out["u1On"])


class TestLowLatencyAutoArmAndDynamicSettings(unittest.TestCase):
    def test_auto_bypass_on_newly_armed_track_while_enabled(self):
        out = _run_node(
            _harness(
                """
session.tracks = [
  {
    id: 't1', name: 'Vox 1', arm: true, real: true,
    devices: [{ id: 'v1', index: 0, name: 'Pitch Correct', on: true, real: true }],
  },
  {
    id: 't2', name: 'Vox 2', arm: false, real: true,
    devices: [
      { id: 'v2a', index: 0, name: 'Channel EQ', on: true, real: true },
      { id: 'v2b', index: 1, name: 'Resonance Suppressor', on: true, real: true },
    ],
  },
];
session.master = { id: 'master', name: 'Master', isMaster: true, real: true, devices: [] };

HX.mcp.connected = true;
HX.mcp._handlers.engine_get_latency = () => ({ sample_rate: 48000 });
HX.mcp._handlers.track_get_latency = () => null;

await HX.lowLatency.setEnabled(true);
const beforeArm = HX.lowLatency.getSummary();

// Now arm Track 2 while Low-Latency Mode is ON
session.tracks[1].arm = true;
HX.emit('param', { trackId: 't2', param: 'arm', before: false, after: true });
await new Promise((r) => setTimeout(r, 20));
const afterArm = HX.lowLatency.getSummary();

const t2EqOn = session.tracks[1].devices[0].on;
const t2ResOn = session.tracks[1].devices[1].on;
const t2ResLl = !!session.tracks[1].devices[1]._llBypassed;

await HX.lowLatency.setEnabled(false);
const afterOff = {
  v1On: session.tracks[0].devices[0].on,
  v2bOn: session.tracks[1].devices[1].on,
  bypassedCount: HX.lowLatency.getSummary().bypassedCount,
  historyLen: HX.S.history.length,
};

console.log(JSON.stringify({ beforeArm, afterArm, t2EqOn, t2ResOn, t2ResLl, afterOff }));
"""
            )
        )
        self.assertEqual(out["beforeArm"]["bypassedCount"], 1)
        self.assertAlmostEqual(out["beforeArm"]["savedMs"], 18.0, places=1)
        self.assertEqual(out["afterArm"]["bypassedCount"], 2)
        self.assertAlmostEqual(out["afterArm"]["savedMs"], 36.0, places=1)
        self.assertTrue(out["t2EqOn"])
        self.assertFalse(out["t2ResOn"])
        self.assertTrue(out["t2ResLl"])
        # Both tracks restored cleanly on disable with zero Undo pollution
        self.assertTrue(out["afterOff"]["v1On"])
        self.assertTrue(out["afterOff"]["v2bOn"])
        self.assertEqual(out["afterOff"]["bypassedCount"], 0)
        self.assertEqual(out["afterOff"]["historyLen"], 0)

    def test_dynamic_threshold_and_include_master_reapply_and_persistence(self):
        out = _run_node(
            _harness(
                """
session.tracks = [
  {
    id: 't1', name: 'Vocal', arm: true,
    devices: [
      { id: 'd1', name: 'True Peak Limiter', on: true },      // 12.0 ms
      { id: 'd2', name: 'HypnoMix Entrancer', on: true },     // 6.0 ms
    ],
  },
];
session.master = {
  id: 'master', name: 'Master', isMaster: true,
  devices: [{ id: 'dm', name: 'Master Suite', on: true }], // 42.7 ms
};

await HX.lowLatency.setEnabled(true); // threshold 10ms -> True Peak Limiter + Master Suite bypassed
const at10 = HX.lowLatency.getSummary();

await HX.lowLatency.setThreshold(5); // threshold 5ms -> Entrancer (6ms) ALSO bypassed
const at5 = HX.lowLatency.getSummary();

await HX.lowLatency.setThreshold(20); // threshold 20ms -> Limiter + Entrancer restored; only Master Suite stays bypassed
const at20 = HX.lowLatency.getSummary();

await HX.lowLatency.setIncludeMaster(false); // Master excluded -> Master Suite restored
const noMaster = HX.lowLatency.getSummary();

const persisted = JSON.parse(localStorage.getItem('hx.low_latency'));
console.log(JSON.stringify({
  at10, at5, at20, noMaster, persisted,
  d1On: session.tracks[0].devices[0].on,
  d2On: session.tracks[0].devices[1].on,
  dmOn: session.master.devices[0].on,
}));
"""
            )
        )
        self.assertEqual(out["at10"]["bypassedCount"], 2)
        self.assertEqual(out["at5"]["bypassedCount"], 3)
        self.assertEqual(out["at20"]["bypassedCount"], 1)
        self.assertEqual(out["noMaster"]["bypassedCount"], 0)
        self.assertTrue(out["d1On"])
        self.assertTrue(out["d2On"])
        self.assertTrue(out["dmOn"])
        self.assertEqual(out["persisted"]["thresholdMs"], 20)
        self.assertFalse(out["persisted"]["includeMaster"])

    def test_persistence_restores_settings_on_reload_with_clamping(self):
        pre = {
            "hx.low_latency": json.dumps(
                {
                    "enabled": True,
                    "thresholdMs": 250,  # out of range -> clamped to 100
                    "includeMaster": False,
                    "autoOnArmed": False,
                    "showBadges": False,
                }
            )
        }
        out = _run_node(
            _harness(
                """
console.log(JSON.stringify(HX.lowLatency.getSummary()));
""",
                pre_storage=pre,
            )
        )
        self.assertFalse(out["enabled"])  # cold boot never starts bypassed silently
        self.assertEqual(out["thresholdMs"], 100)
        self.assertFalse(out["includeMaster"])
        self.assertFalse(out["autoOnArmed"])
        self.assertFalse(out["showBadges"])


class TestLowLatencyBadges(unittest.TestCase):
    def test_device_and_track_badges(self):
        out = _run_node(
            _harness(
                """
session.tracks = [
  {
    id: 't1', name: 'Vocal', arm: true,
    devices: [
      { id: 'd0', name: 'Channel EQ', on: true },          // 0.0 ms -> null
      { id: 'd1', name: 'Glue Compressor', on: true },     // 1.2 ms -> ll-ok
      { id: 'd2', name: 'Master Suite', on: true },        // 42.7 ms -> ll-warn, then ll-bypassed
    ],
  },
];
const t = session.tracks[0];
const b0 = HX.lowLatency.deviceBadge(t, t.devices[0], 0);
const b1 = HX.lowLatency.deviceBadge(t, t.devices[1], 1);
const b2 = HX.lowLatency.deviceBadge(t, t.devices[2], 2);
const tbBefore = HX.lowLatency.trackBadge(t);

await HX.lowLatency.setEnabled(true);
const b2After = HX.lowLatency.deviceBadge(t, t.devices[2], 2);
const tbAfter = HX.lowLatency.trackBadge(t);

HX.lowLatency.setShowBadges(false);
const hiddenDev = HX.lowLatency.deviceBadge(t, t.devices[2], 2);
const hiddenTrk = HX.lowLatency.trackBadge(t);

console.log(JSON.stringify({
  b0: b0,
  b1: b1 && { text: b1.textContent, classes: b1.classList.toArray() },
  b2: b2 && { text: b2.textContent, classes: b2.classList.toArray() },
  tbBefore: tbBefore && { text: tbBefore.textContent, classes: tbBefore.classList.toArray() },
  b2After: b2After && { text: b2After.textContent, classes: b2After.classList.toArray() },
  tbAfter: tbAfter && { text: tbAfter.textContent, classes: tbAfter.classList.toArray() },
  hiddenDev,
  hiddenTrk,
}));
"""
            )
        )
        self.assertIsNone(out["b0"])
        self.assertEqual(out["b1"]["text"], "1.2 ms")
        self.assertIn("ll-badge", out["b1"]["classes"])
        self.assertIn("ll-ok", out["b1"]["classes"])
        self.assertEqual(out["b2"]["text"], "42.7 ms")
        self.assertIn("ll-warn", out["b2"]["classes"])
        self.assertEqual(out["tbBefore"]["text"], "43.9 ms")
        self.assertIn("ll-track-lat", out["tbBefore"]["classes"])
        self.assertIn("ll-warn", out["tbBefore"]["classes"])

        # After enabling LL: Master Suite shows LL Bypassed; track latency drops to 1.2 ms (ll-ok)
        self.assertEqual(out["b2After"]["text"], "LL Bypassed")
        self.assertIn("ll-bypassed", out["b2After"]["classes"])
        self.assertEqual(out["tbAfter"]["text"], "1.2 ms")
        self.assertIn("ll-ok", out["tbAfter"]["classes"])

        # Hidden when showBadges = false
        self.assertIsNone(out["hiddenDev"])
        self.assertIsNone(out["hiddenTrk"])


if __name__ == "__main__":
    unittest.main()
