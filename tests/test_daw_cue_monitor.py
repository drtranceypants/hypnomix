"""Unit tests for Headphone / Cue Monitoring & Master Monitor Control (HX.cueMon)."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
CUE_JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "cue_monitor.js"


def run_node(script: str, preload_storage: dict | None = None) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    init_storage = json.dumps(preload_storage or {})
    harness = f"""
const fs = require('fs');

function makeClassList(initial = []) {{
  const set = new Set(initial);
  return {{
    add(...cs) {{ cs.forEach((c) => set.add(c)); }},
    remove(...cs) {{ cs.forEach((c) => set.delete(c)); }},
    toggle(c, force) {{
      const on = force === undefined ? !set.has(c) : !!force;
      if (on) set.add(c); else set.delete(c);
      return on;
    }},
    contains(c) {{ return set.has(c); }},
    toArray() {{ return [...set]; }},
  }};
}}

function makeEl(sel, attrs, ...kids) {{
  const m = String(sel).match(/^([a-z0-9]+)?((?:[.#][\\w-]+)*)$/i);
  const tag = (m && m[1]) || 'div';
  const cls = [];
  let id = '';
  if (m && m[2]) {{
    m[2].replace(/([.#])([\\w-]+)/g, (_, t, n) => {{
      if (t === '.') cls.push(n); else id = n;
    }});
  }}
  const el = {{
    nodeType: 1,
    tagName: tag.toUpperCase(),
    id,
    classList: makeClassList(cls),
    attrs: {{}},
    children: [],
    style: {{ setProperty(k, v) {{ this[k] = v; }} }},
    textContent: '',
    value: '',
    selected: false,
    hidden: false,
    _listeners: {{}},
    setAttribute(k, v) {{
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'value') this.value = String(v);
    }},
    getAttribute(k) {{ return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }},
    addEventListener(ev, fn) {{ (this._listeners[ev] = this._listeners[ev] || []).push(fn); }},
    dispatch(ev, eventObj = {{}}) {{
      const e = Object.assign({{ target: this, stopPropagation() {{}}, preventDefault() {{}} }}, eventObj);
      (this._listeners[ev] || []).forEach((fn) => fn(e));
    }},
    append(...xs) {{
      for (const x of xs.flat()) {{
        if (x == null || x === false) continue;
        if (typeof x === 'string' || typeof x === 'number') {{
          this.textContent += String(x);
        }} else {{
          this.children.push(x);
        }}
      }}
    }},
  }};
  if (attrs) {{
    for (const k in attrs) {{
      const v = attrs[k];
      if (v == null || v === false) continue;
      if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'hidden') el.hidden = !!v;
      else if (k === 'text') el.textContent = String(v);
      else el.setAttribute(k, v === true ? '' : v);
    }}
  }}
  el.append(...kids);
  if (el.id) global._domById[el.id] = el;
  return el;
}}

global._domById = {{}};
const body = makeEl('body');
global.document = {{
  body,
  head: null,
  createElement: (tag) => makeEl(tag),
  createTextNode: (t) => String(t),
  getElementById: (id) => global._domById[id] || null,
  querySelector: (sel) => (sel.startsWith('#') ? (global._domById[sel.slice(1)] || null) : null),
}};

const _store = {init_storage};
global.localStorage = {{
  getItem(k) {{ return Object.prototype.hasOwnProperty.call(_store, k) ? _store[k] : null; }},
  setItem(k, v) {{ _store[k] = String(v); }},
  _dump() {{ return _store; }},
}};

const _events = {{}};
const _emitted = [];
const _logs = [];

global.window = {{
  HX: {{
    h: makeEl,
    $: (sel) => global.document.querySelector(sel),
    on(ev, fn) {{ (_events[ev] = _events[ev] || []).push(fn); }},
    emit(ev, data) {{ _emitted.push([ev, data]); (_events[ev] || []).forEach((fn) => fn(data)); }},
    log(kind, msg) {{ _logs.push([kind, msg]); }},
    S: {{
      ui: {{}},
      session: {{
        tracks: [],
        returns: [],
        master: {{ id: '1', name: 'Master', isMaster: true, faderDb: 0, pan: 0, devices: [], sends: [] }},
      }},
    }},
    T: {{ metro: true, clickGainDb: -3 }},
    track(id) {{
      const s = global.window.HX.S.session;
      const all = [...s.tracks, ...s.returns, s.master];
      return all.find((t) => t && String(t.id) === String(id)) || null;
    }},
    mcp: {{
      connected: false,
      has: () => true,
      async call() {{ return {{}}; }},
    }},
  }},
}};

eval(fs.readFileSync({json.dumps(str(CUE_JS))}, 'utf8'));
const CM = global.window.HX.cueMon;
const HX = global.window.HX;

(async () => {{
{script}
}})().catch((e) => {{ console.error(e && e.stack || e); process.exit(1); }});
"""
    proc = subprocess.run(
        [node, "-e", harness],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False, timeout=_timeouts.scaled(120),
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"node failed ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout.strip())


class TestDawCueMonitor(unittest.TestCase):
    def test_defaults_and_localstorage_persistence(self):
        out = run_node("""
const defState = CM.getState();
await CM.setSoloMode('cue');
await CM.setCueVolume(-6.5);
await CM.setCueMute(true);
CM.setHeadphoneMix(0.25);
await CM.setMetronomeOutput('cue');
CM.setDimDb(-18);
await CM.setMono(true);
const savedRaw = localStorage.getItem('hx.cue_monitor');
console.log(JSON.stringify({ defState, saved: JSON.parse(savedRaw), after: CM.getState() }));
""")
        d = out["defState"]
        self.assertEqual(d["soloMode"], "sip")
        self.assertEqual(d["cueOutPair"], "1-2")
        self.assertEqual(d["cueVolumeDb"], 0.0)
        self.assertFalse(d["cueMute"])
        self.assertEqual(d["headphoneMix"], 0.5)
        self.assertEqual(d["metronomeOutput"], "master")
        self.assertEqual(d["dimDb"], -12)
        self.assertFalse(d["mono"])

        # Reload with persisted (and out-of-range) values to verify hydration + clamping
        hydrated = run_node(
            "console.log(JSON.stringify(CM.getState()));",
            preload_storage={
                "hx.cue_monitor": json.dumps({
                    "soloMode": "cue",
                    "cueOutPair": "3-4",
                    "cueVolumeDb": 99,
                    "cueMute": True,
                    "headphoneMix": -5,
                    "metronomeOutput": "both",
                    "dimDb": -24,
                    "mono": True,
                })
            },
        )
        self.assertEqual(hydrated["soloMode"], "cue")
        self.assertEqual(hydrated["cueOutPair"], "3-4")
        self.assertEqual(hydrated["cueVolumeDb"], 6.0)
        self.assertTrue(hydrated["cueMute"])
        self.assertEqual(hydrated["headphoneMix"], 0.0)
        self.assertEqual(hydrated["metronomeOutput"], "both")
        self.assertEqual(hydrated["dimDb"], -24)
        self.assertTrue(hydrated["mono"])

    def test_output_pair_grouping_from_io_list_hardware(self):
        out = run_node("""
const calls = [];
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) {
    calls.push([name, args]);
    return {
      ports: [
        { port: 'system:playback_1', channel: 0 },
        { port: 'system:playback_2', channel: 1 },
        { port: 'system:playback_3', channel: 2 },
        { port: 'system:playback_4', channel: 3 },
        { port: 'system:playback_5', channel: 4 },
        { port: 'system:playback_6', channel: 5 },
      ],
    };
  },
};
const multi = await CM.refreshOutputs();
const multiState = CM.getState();

// Now simulate a 2-channel audio interface
HX.mcp.call = async (name, args) => {
  calls.push([name, args]);
  return { outputs: ['system:playback_1', 'system:playback_2'] };
};
const twoCh = await CM.refreshOutputs();
const twoChState = CM.getState();

console.log(JSON.stringify({ calls, multi, multiState, twoCh, twoChState }));
""")
        self.assertEqual(out["calls"][0], ["io_list_hardware", {"direction": "output"}])
        self.assertEqual([p["id"] for p in out["multi"]], ["1-2", "3-4", "5-6"])
        self.assertEqual(out["multi"][0]["ports"], ["system:playback_1", "system:playback_2"])
        self.assertEqual(out["multi"][1]["ports"], ["system:playback_3", "system:playback_4"])
        self.assertEqual(out["multi"][2]["ports"], ["system:playback_5", "system:playback_6"])
        self.assertTrue(out["multiState"]["hasDedicatedCueOut"])
        self.assertEqual(out["multiState"]["hardwareChannelCount"], 6)

        # 2-channel hardware still lists 1-2 and 3-4, with 3-4 marked unavailable + clear note
        self.assertEqual([p["id"] for p in out["twoCh"]], ["1-2", "3-4"])
        self.assertTrue(out["twoCh"][0]["available"])
        self.assertFalse(out["twoCh"][1]["available"])
        self.assertFalse(out["twoChState"]["hasDedicatedCueOut"])
        self.assertIn("2-ch", out["twoChState"]["statusNote"])

    def test_solo_vs_cue_toggling_dom_and_engine(self):
        out = run_node("""
const calls = [];
const soloBtn = HX.h('button#btnSoloCueMode', null, 'Solo');
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) { calls.push([name, args]); return {}; },
};
await CM.setSoloMode('cue');
const cueBodyHas = document.body.classList.contains('cue-solo-mode');
const cueBtnText = soloBtn.textContent;
const cueBtnOn = soloBtn.classList.contains('on');
const cueAria = soloBtn.getAttribute('aria-pressed');

await CM.toggleSoloMode();
const sipBodyHas = document.body.classList.contains('cue-solo-mode');
const sipBtnText = soloBtn.textContent;
const sipBtnOn = soloBtn.classList.contains('on');
const sipAria = soloBtn.getAttribute('aria-pressed');

const cueEvents = _emitted.filter((e) => e[0] === 'cue-monitor').map((e) => e[1].soloMode);
console.log(JSON.stringify({ calls, cueBodyHas, cueBtnText, cueBtnOn, cueAria, sipBodyHas, sipBtnText, sipBtnOn, sipAria, cueEvents }));
""")
        self.assertTrue(out["cueBodyHas"])
        self.assertEqual(out["cueBtnText"], "🎧 Cue")
        self.assertTrue(out["cueBtnOn"])
        self.assertEqual(out["cueAria"], "true")

        self.assertFalse(out["sipBodyHas"])
        self.assertEqual(out["sipBtnText"], "Solo")
        self.assertFalse(out["sipBtnOn"])
        self.assertEqual(out["sipAria"], "false")

        solo_calls = [c[1] for c in out["calls"] if c[0] == "session_set_solo_mode"]
        self.assertEqual(solo_calls, [{"mode": "pre_fader"}, {"mode": "in_place"}])
        self.assertEqual(out["cueEvents"], ["cue", "sip"])

    def test_cue_bus_creation_safe_routing_no_duplicates_and_rollback(self):
        out = run_node("""
const calls = [];
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) {
    calls.push([name, args]);
    if (name === 'io_list_hardware') {
      return { outputs: ['system:playback_1', 'system:playback_2', 'system:playback_3', 'system:playback_4'] };
    }
    if (name === 'track_get_io' && args.track_id === '1') {
      return { trackId: '1', outputs: [['system:playback_1'], ['system:playback_2']] };
    }
    if (name === 'track_get_io' && args.track_id === '42') {
      return { trackId: '42', outputs: [['hypnomix:Master/audio_in 1'], ['hypnomix:Master/audio_in 2']] };
    }
    if (name === 'tracks_list') return { tracks: [] };
    if (name === 'buses_add') return { created: { routes: [{ id: '42', name: 'Cue / Phones' }] } };
    return {};
  },
};

// Concurrent + sequential calls must NEVER create duplicate buses
const [b1, b2] = await Promise.all([CM.ensureCueBus('3-4'), CM.ensureCueBus('3-4')]);
const b3 = await CM.ensureCueBus('3-4');
const busAddCount = calls.filter((c) => c[0] === 'buses_add').length;
const discIdx = calls.findIndex((c) => c[0] === 'route_disconnect_output');
const connIdx = calls.findIndex((c) => c[0] === 'route_connect_output');
const discCalls = calls.filter((c) => c[0] === 'route_disconnect_output').map((c) => c[1]);
const connCalls = calls.filter((c) => c[0] === 'route_connect_output').map((c) => c[1]);
console.log(JSON.stringify({ b1Id: b1.id, b2Id: b2.id, b3Id: b3.id, busAddCount, discIdx, connIdx, discCalls, connCalls }));
""")
        self.assertEqual(out["busAddCount"], 1)
        self.assertEqual(out["b1Id"], "42")
        self.assertEqual(out["b2Id"], "42")
        self.assertEqual(out["b3Id"], "42")
        # Zero-feedback ordering: disconnect from Master happens BEFORE connecting hardware outputs
        self.assertGreaterEqual(out["discIdx"], 0)
        self.assertLess(out["discIdx"], out["connIdx"])
        self.assertEqual(
            [c["port"] for c in out["discCalls"][:2]],
            ["hypnomix:Master/audio_in 1", "hypnomix:Master/audio_in 2"],
        )
        self.assertEqual(
            [c["port"] for c in out["connCalls"][:2]],
            ["system:playback_3", "system:playback_4"],
        )
        self.assertTrue(all(c["exclusive"] is True for c in out["connCalls"]))

        # Verify rollback when route_connect_output fails & refusal on 2-ch hardware
        rb = run_node("""
const calls = [];
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) {
    calls.push([name, args]);
    if (name === 'io_list_hardware') return { outputs: ['system:playback_1', 'system:playback_2', 'system:playback_3', 'system:playback_4'] };
    if (name === 'track_get_io' && args.track_id === '1') return { outputs: [['system:playback_1'], ['system:playback_2']] };
    if (name === 'buses_add') return { id: '88' };
    if (name === 'route_connect_output') throw new Error('Port busy');
    return {};
  },
};
let err = null;
try { await CM.ensureCueBus('3-4'); } catch (e) { err = e.message; }
const removed = calls.filter((c) => c[0] === 'track_remove').map((c) => c[1]);

// Now switch to 2-ch hardware and ensure no bus is added for 3-4
calls.length = 0;
HX.mcp.call = async (name, args) => {
  calls.push([name, args]);
  if (name === 'io_list_hardware') return { outputs: ['system:playback_1', 'system:playback_2'] };
  return {};
};
await CM.refreshOutputs();
const twoChRes = await CM.ensureCueBus('3-4');
const twoChAdds = calls.filter((c) => c[0] === 'buses_add').length;
console.log(JSON.stringify({ err, removed, twoChRes, twoChAdds, note: CM.getState().statusNote }));
""")
        self.assertIn("Port busy", rb["err"])
        self.assertEqual(rb["removed"], [{"track_id": "88", "confirm": True}])
        self.assertIsNone(rb["twoChRes"])
        self.assertEqual(rb["twoChAdds"], 0)
        self.assertTrue(len(rb["note"]) > 0)

    def test_cue_volume_clamping_mute_and_gain_tool_sync(self):
        out = run_node("""
const calls = [];
HX.S.session.returns.push({ id: '42', name: 'Cue / Phones', isReturn: true, isCueBus: true, faderDb: 0, mute: false });
HX.mcp = {
  connected: true,
  has: (name) => name === 'track_set_fader_db' || name === 'track_set_mute',
  async call(name, args) { calls.push([name, args]); return {}; },
};
const low = await CM.setCueVolume(-99);
const high = await CM.setCueVolume(20);
const mid = await CM.setCueVolume(-6.34);
const bad = await CM.setCueVolume('not-a-number');
await CM.setCueMute(true);

// Also test fallback when engine/shim exposes track_set_gain instead of track_set_fader_db
HX.mcp.has = (name) => name === 'track_set_gain';
await CM.setCueVolume(-12);

console.log(JSON.stringify({ low, high, mid, bad, calls, state: CM.getState() }));
""")
        self.assertEqual(out["low"], -48.0)
        self.assertEqual(out["high"], 6.0)
        self.assertEqual(out["mid"], -6.3)
        self.assertEqual(out["bad"], -6.3)
        self.assertTrue(out["state"]["cueMute"])
        self.assertEqual(out["state"]["cueVolumeDb"], -12.0)

        fader_calls = [c for c in out["calls"] if c[0] == "track_set_fader_db"]
        self.assertEqual([c[1]["db"] for c in fader_calls], [-48.0, 6.0, -6.3])
        self.assertIn(["track_set_mute", {"id": "42", "value": True}], out["calls"])
        self.assertIn(["track_set_gain", {"id": "42", "db": -12.0}], out["calls"])

    def test_metronome_output_switching_and_mono_check(self):
        out = run_node("""
const calls = [];
const monoBtn = HX.h('button#btnMonMono', null, 'Mono');
HX.S.session.master.devices = [
  {
    name: 'Stereo Utility',
    index: 2,
    params: [{ n: 'Width', index: 4, v: 1.0, min: 0.0, max: 2.0 }],
  },
];
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) { calls.push([name, args]); return {}; },
};

const m1 = await CM.setMetronomeOutput('cue');
const m2 = await CM.setMetronomeOutput('both');
const mBad = await CM.setMetronomeOutput('invalid');

// Mono check without DJ Mode active: drives Master Stereo Utility plugin width
await CM.setMono(true);
const monoOnBtn = monoBtn.classList.contains('on');
const monoAria = monoBtn.getAttribute('aria-pressed');
await CM.setMono(false);
const monoOffBtn = monoBtn.classList.contains('on');

// Mono check without any Utility plugin on Master: falls back cleanly to track_set_pan
HX.S.session.master.devices = [];
HX.S.session.master.pan = 0.4;
await CM.setMono(true);
await CM.setMono(false);

console.log(JSON.stringify({ m1, m2, mBad, clickOut: HX.T.clickOutput, monoOnBtn, monoAria, monoOffBtn, calls }));
""")
        self.assertEqual(out["m1"], "cue")
        self.assertEqual(out["m2"], "both")
        self.assertEqual(out["mBad"], "both")
        self.assertEqual(out["clickOut"], "both")
        click_calls = [c for c in out["calls"] if c[0] == "transport_set_click"]
        self.assertEqual(len(click_calls), 2)

        self.assertTrue(out["monoOnBtn"])
        self.assertEqual(out["monoAria"], "true")
        self.assertFalse(out["monoOffBtn"])

        plug_calls = [c[1] for c in out["calls"] if c[0] == "plugin_set_parameter_by_index_value"]
        self.assertEqual(len(plug_calls), 2)
        self.assertEqual(plug_calls[0], {"id": "1", "pluginIndex": 2, "parameterIndex": 4, "value": 0})
        self.assertEqual(plug_calls[1], {"id": "1", "pluginIndex": 2, "parameterIndex": 4, "value": 1})

        pan_calls = [c[1] for c in out["calls"] if c[0] == "track_set_pan"]
        self.assertEqual(len(pan_calls), 2)
        self.assertEqual(pan_calls[0]["position"], 0.5)
        self.assertAlmostEqual(pan_calls[1]["position"], 0.3, places=4)

    def test_set_track_monitor_and_monitor_ui_widgets(self):
        out = run_node("""
const calls = [];
const trk = { id: '7', name: 'Lead Vox', monitor: 'auto', isMaster: false };
HX.S.session.tracks.push(trk);
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) { calls.push([name, args]); return { monitoring: args.mode }; },
};

const pills = CM.renderMonitorPills(trk);
const cycle = CM.renderMonitorCycleBtn(trk);
const initialCycle = cycle.textContent;

// Click 'In' pill
pills.children[0].dispatch('click');
await new Promise((r) => setTimeout(r, 10));
const afterIn = trk.monitor;

// Click cycle button (input -> disk/Off -> auto)
cycle.dispatch('click');
await new Promise((r) => setTimeout(r, 10));
const afterCycle1 = trk.monitor;
const cycleText1 = cycle.textContent;

cycle.dispatch('click');
await new Promise((r) => setTimeout(r, 10));
const afterCycle2 = trk.monitor;
const cycleText2 = cycle.textContent;

// Direct API call with alias
await CM.setTrackMonitor(trk, 'off');
const afterAlias = trk.monitor;

const paramEvents = _emitted.filter((e) => e[0] === 'param').map((e) => e[1]);
console.log(JSON.stringify({
  pillClass: pills.classList.toArray(),
  pillLabels: pills.children.map((b) => b.textContent),
  initialCycle,
  afterIn,
  afterCycle1,
  cycleText1,
  afterCycle2,
  cycleText2,
  afterAlias,
  calls,
  paramEvents,
}));
""")
        self.assertIn("mon-pills", out["pillClass"])
        self.assertEqual(out["pillLabels"], ["In", "Auto", "Off"])
        self.assertEqual(out["initialCycle"], "Auto")
        self.assertEqual(out["afterIn"], "input")
        self.assertEqual(out["afterCycle1"], "disk")
        self.assertEqual(out["cycleText1"], "Off")
        self.assertEqual(out["afterCycle2"], "auto")
        self.assertEqual(out["cycleText2"], "Auto")
        self.assertEqual(out["afterAlias"], "disk")

        self.assertEqual(
            out["calls"],
            [
                ["track_set_monitoring", {"track_id": "7", "mode": "input"}],
                ["track_set_monitoring", {"track_id": "7", "mode": "disk"}],
                ["track_set_monitoring", {"track_id": "7", "mode": "auto"}],
                ["track_set_monitoring", {"track_id": "7", "mode": "disk"}],
            ],
        )
        self.assertEqual(
            out["paramEvents"],
            [
                {"trackId": "7", "param": "monitor", "value": "input"},
                {"trackId": "7", "param": "monitor", "value": "disk"},
                {"trackId": "7", "param": "monitor", "value": "auto"},
                {"trackId": "7", "param": "monitor", "value": "disk"},
            ],
        )

    def test_render_master_section_dom_and_interactions(self):
        out = run_node("""
const sec = CM.renderMasterSection(HX.S.session.master);
const { modeBtn, outSel, muteBtn, volVal, clickBtn } = sec._refs;

const initial = {
  classes: sec.classList.toArray(),
  modeText: modeBtn.textContent,
  outOpts: outSel.children.map((o) => o.value),
  volText: volVal.textContent,
  clickText: clickBtn.textContent,
};

// Toggle Solo -> Cue
modeBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 10));

// Switch Cue Out dropdown -> 3-4
outSel.value = '3-4';
outSel.dispatch('change', { target: { value: '3-4' } });
await new Promise((r) => setTimeout(r, 10));

// Adjust Cue volume via keyboard ArrowUp (+1 dB) & mute toggle
volVal.dispatch('keydown', { key: 'ArrowUp' });
await new Promise((r) => setTimeout(r, 10));
const volAfterUp = volVal.textContent;

muteBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 10));
const volAfterMute = volVal.textContent;

// Cycle Click -> Cue -> Both
clickBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 10));
const clickCue = clickBtn.textContent;

clickBtn.dispatch('click');
await new Promise((r) => setTimeout(r, 10));
const clickBoth = clickBtn.textContent;

console.log(JSON.stringify({
  initial,
  afterMode: modeBtn.textContent,
  afterOut: outSel.value,
  volAfterUp,
  volAfterMute,
  clickCue,
  clickBoth,
  state: CM.getState(),
}));
""")
        self.assertIn("cue-sec", out["initial"]["classes"])
        self.assertEqual(out["initial"]["modeText"], "Solo")
        self.assertEqual(out["initial"]["outOpts"], ["1-2", "3-4"])
        self.assertEqual(out["initial"]["volText"], "0.0 dB")
        self.assertEqual(out["initial"]["clickText"], "Click → Master")

        self.assertEqual(out["afterMode"], "🎧 Cue")
        self.assertEqual(out["afterOut"], "3-4")
        self.assertEqual(out["volAfterUp"], "+1.0 dB")
        self.assertEqual(out["volAfterMute"], "MUTED")
        self.assertEqual(out["clickCue"], "Click → Cue")
        self.assertEqual(out["clickBoth"], "Click → Both")
        self.assertEqual(out["state"]["soloMode"], "cue")
        self.assertEqual(out["state"]["cueOutPair"], "3-4")
        self.assertEqual(out["state"]["cueVolumeDb"], 1.0)
        self.assertTrue(out["state"]["cueMute"])
        self.assertEqual(out["state"]["metronomeOutput"], "both")


if __name__ == "__main__":
    unittest.main()
