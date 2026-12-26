"""Unit tests for Ableton Live 12 style Mixer I/O Routing Matrix (HX.ioRouting)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW = ROOT / "hypnomix" / "app" / "daw"
IO_JS = DAW / "js" / "io_routing.js"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not available")
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True, encoding="utf-8",
        check=True, timeout=_timeouts.scaled(120),
    )
    return json.loads(proc.stdout.strip())


class TestDawIoRoutingStatic(unittest.TestCase):
    def test_script_loaded_before_mixer(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        io_idx = html.find('<script src="js/io_routing.js"></script>')
        mx_idx = html.find('<script src="js/mixer.js"></script>')
        self.assertGreater(io_idx, 0, "io_routing.js must be loaded in index.html")
        self.assertGreater(mx_idx, io_idx, "io_routing.js must load before mixer.js")

    def test_mixer_wires_toggle_and_section(self):
        mx = (DAW / "js" / "mixer.js").read_text(encoding="utf-8")
        self.assertIn("HX.ioRouting.renderToggleButton()", mx)
        self.assertIn("HX.ioRouting.renderSection(t)", mx)
        self.assertIn("HX.on('io-routing-vis'", mx)
        self.assertIn("HX.on('io-routing'", mx)

    def test_css_defines_io_styles(self):
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        for sel in (".mx-tools", ".mx-io-toggle", ".strip .s-io", ".strip .io-row", ".strip .io-sel"):
            self.assertIn(sel, css)

    def test_docs_and_wiki_updated(self):
        wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        app_md = (ROOT / "docs" / "APP.md").read_text(encoding="utf-8")
        self.assertIn("I-O", wiki)
        self.assertIn("Resampling", wiki)
        self.assertIn("io_routing.js", app_md)
        self.assertIn("route_connect_output", app_md)


class TestDawIoRoutingRuntime(unittest.TestCase):
    def test_routing_options_demo_commit_and_engine_calls(self):
        js = f"""
const fs = require('fs');
const listeners = {{}};
const logs = [];
const commits = [];
const mcpCalls = [];

function makeEl(tag, attrs, ...children) {{
  const el = {{
    tag, attrs: attrs || {{}}, children: [], value: '', selected: false,
    append(...xs) {{ for (const x of xs) if (x != null) this.children.push(x); }},
    addEventListener(ev, fn) {{ this['on_' + ev] = fn; }},
  }};
  el.append(...children);
  return el;
}}

const audioTrack = {{ id: 't1', name: 'Vox', kind: 'audio', real: true, isMaster: false, isReturn: false }};
const midiTrack = {{ id: 't2', name: 'Keys', kind: 'midi', real: true, isMaster: false, isReturn: false }};
const midiTrack2 = {{ id: 't3', name: 'Synth', kind: 'midi', real: true, isMaster: false, isReturn: false }};
const returnBus = {{ id: 'r1', name: 'Reverb', kind: 'audio', real: true, isMaster: false, isReturn: true }};
const masterTrack = {{ id: 'm', name: 'Master', kind: 'audio', real: true, isMaster: true, isReturn: false }};
const allTracks = [audioTrack, midiTrack, midiTrack2, returnBus, masterTrack];

global.localStorage = {{ _m: {{}}, getItem(k) {{ return this._m[k] || null; }}, setItem(k, v) {{ this._m[k] = String(v); }} }};
global.window = {{
  HX: {{
    S: {{ session: {{ tracks: [audioTrack, midiTrack, midiTrack2], returns: [returnBus], master: masterTrack }} }},
    h: makeEl,
    track: (id) => allTracks.find((x) => x.id === id) || null,
    on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    emit: (ev, arg) => {{ (listeners[ev] || []).forEach((fn) => fn(arg)); }},
    log: (kind, msg) => logs.push([kind, msg]),
    mcp: {{
      connected: false,
      has: (name) => name === 'route_connect_output' || name === 'route_disconnect_output',
      call: async (tool, args) => {{ mcpCalls.push({{ tool, args }}); return {{ ok: true }}; }},
    }},
    liveEngine: {{
      send: async () => ({{}}),
    }},
    describeOp: (op) => ({{ tool: 'other', args: op }}),
    commit: async (label, ops) => {{
      commits.push({{ label, ops }});
      for (const op of ops) {{
        const h = window.HX.opHandlers[op.param];
        if (h && h.apply) h.apply(op, op.after);
        await window.HX.liveEngine.send(op, op.after);
      }}
    }},
  }},
}};

eval(fs.readFileSync({json.dumps(str(IO_JS))}, 'utf8'));
const IO = window.HX.ioRouting;

(async () => {{
  const initVis = IO.isVisible();
  const hiddenSec = IO.renderSection(audioTrack);
  IO.toggle();
  const afterToggleVis = IO.isVisible();
  const masterSec = IO.renderSection(masterTrack);
  const audioSec = IO.renderSection(audioTrack);
  const midiSec = IO.renderSection(midiTrack);

  const audioToOpts = IO.listAudioToOptions(audioTrack).map((o) => o.value);
  const audioFromOpts = IO.listAudioFromOptions(audioTrack).map((o) => o.value);
  const midiChCount = IO.listMidiChannelOptions().length;

  // Demo mode commit
  await IO.setRouting(audioTrack, {{ audioTo: 'bus:r1', audioFrom: 'resampling' }}, 'Route Vox');
  const demoState = IO.getState(audioTrack);

  // Connected engine mode: connect to master, then disconnect to sends-only
  window.HX.mcp.connected = true;
  await IO.setRouting(audioTrack, {{ audioTo: 'master' }}, 'Vox to Master');
  await IO.setRouting(audioTrack, {{ audioTo: 'sends-only' }}, 'Vox Sends Only');

  // MIDI routing commit
  await IO.setRouting(midiTrack, {{ midiTo: 'track:t3', midiChannel: '4' }}, 'Keys MIDI');
  const midiState = IO.getState(midiTrack);

  console.log(JSON.stringify({{
    initVis,
    hiddenSecNull: hiddenSec === null,
    afterToggleVis,
    masterSecNull: masterSec === null,
    audioRows: audioSec ? audioSec.children.length : 0,
    midiRows: midiSec ? midiSec.children.length : 0,
    audioToOpts,
    audioFromOpts,
    midiChCount,
    demoState,
    midiState,
    commitCount: commits.length,
    mcpCalls,
    mockLogCount: logs.length,
  }}));
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        res = _run_node(js)
        self.assertFalse(res["initVis"])
        self.assertTrue(res["hiddenSecNull"])
        self.assertTrue(res["afterToggleVis"])
        self.assertTrue(res["masterSecNull"])
        self.assertEqual(res["audioRows"], 2)  # From + To
        self.assertEqual(res["midiRows"], 4)   # M-In + M-To + Ch + To
        self.assertIn("master", res["audioToOpts"])
        self.assertIn("bus:r1", res["audioToOpts"])
        self.assertIn("sends-only", res["audioToOpts"])
        self.assertEqual(res["audioFromOpts"], ["default", "resampling"])
        self.assertEqual(res["midiChCount"], 17)  # All + 1..16
        self.assertEqual(res["demoState"]["audioTo"], "bus:r1")
        self.assertEqual(res["demoState"]["audioFrom"], "resampling")
        self.assertEqual(res["midiState"]["midiTo"], "track:t3")
        self.assertEqual(res["midiState"]["midiChannel"], "4")
        self.assertEqual(res["commitCount"], 4)
        self.assertGreaterEqual(res["mockLogCount"], 1)

        tools = [c["tool"] for c in res["mcpCalls"]]
        self.assertEqual(tools.count("route_connect_output"), 2)
        self.assertEqual(tools.count("route_disconnect_output"), 2)
        self.assertTrue(all(c["args"]["exclusive"] is True for c in res["mcpCalls"] if c["tool"] == "route_connect_output"))

    def test_audio_input_clears_all_channels_resampling_and_midi_out_feedback(self):
        js = f"""
const fs = require('fs');
const listeners = {{}};
const logs = [];
const toasts = [];
const mcpCalls = [];

// Track real stereo input connections per channel
let trackInputs = [['system:capture_7'], ['system:capture_8']];

function makeEl(tag, attrs, ...children) {{
  const el = {{
    tag, attrs: attrs || {{}}, children: [], value: '', selected: false,
    append(...xs) {{ for (const x of xs) if (x != null) this.children.push(x); }},
    addEventListener(ev, fn) {{ this['on_' + ev] = fn; }},
  }};
  el.append(...children);
  return el;
}}

const audioTrack = {{ id: 't1', name: 'Vox', kind: 'audio', real: true, isMaster: false, isReturn: false }};
const midiTrack = {{ id: 't2', name: 'Keys', kind: 'midi', real: true, isMaster: false, isReturn: false }};
const midiTrack2 = {{ id: 't3', name: 'Synth', kind: 'midi', real: true, isMaster: false, isReturn: false }};
const masterTrack = {{ id: 'm', name: 'Master', kind: 'audio', real: true, isMaster: true, isReturn: false }};
const allTracks = [audioTrack, midiTrack, midiTrack2, masterTrack];
const engineTools = [
  'io_list_hardware', 'track_get_io', 'track_connect_input', 'track_disconnect_input',
  'route_connect_output', 'route_disconnect_output', 'midi_track_connect_input',
  'midi_track_disconnect_input', 'midi_virtual_route',
];

global.localStorage = {{ _m: {{}}, getItem(k) {{ return this._m[k] || null; }}, setItem(k, v) {{ this._m[k] = String(v); }} }};
global.window = {{
  HX: {{
    S: {{ session: {{ tracks: [audioTrack, midiTrack, midiTrack2], returns: [], master: masterTrack }} }},
    h: makeEl,
    track: (id) => allTracks.find((x) => x.id === id) || null,
    on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    emit: (ev, arg) => {{ (listeners[ev] || []).forEach((fn) => fn(arg)); }},
    log: (kind, msg) => logs.push([kind, msg]),
    toast: (msg) => toasts.push(msg),
    mcp: {{
      connected: true,
      tools: engineTools,
      has: (name) => engineTools.includes(name),
      call: async (tool, args) => {{
        mcpCalls.push({{ tool, args }});
        if (tool === 'io_list_hardware') {{
          return {{ ports: [
            {{ port: 'system:capture_1', pretty_name: 'In 1', channel: 0 }},
            {{ port: 'system:capture_2', pretty_name: 'In 2', channel: 1 }},
          ] }};
        }}
        if (tool === 'track_get_io') {{
          return {{ trackId: args.track_id, inputs: trackInputs.map((c) => c.slice()), outputs: [['hypnomix:Master/audio_in 1'], ['hypnomix:Master/audio_in 2']] }};
        }}
        if (tool === 'track_disconnect_input') {{
          const ch = typeof args.channel === 'number' ? args.channel : 0;
          if (args.port) trackInputs[ch] = (trackInputs[ch] || []).filter((p) => p !== args.port);
          else trackInputs[ch] = [];
          return {{ ok: true }};
        }}
        if (tool === 'track_connect_input') {{
          const ch = typeof args.channel === 'number' ? args.channel : 0;
          if (String(args.port).indexOf('Master/audio_out') >= 0) {{
            throw new Error('Port not found: ' + args.port);
          }}
          if (args.exclusive) trackInputs[ch] = [args.port];
          else trackInputs[ch] = (trackInputs[ch] || []).concat([args.port]);
          return {{ ok: true }};
        }}
        return {{ ok: true }};
      }},
    }},
    liveEngine: {{
      send: async () => ({{}}),
    }},
    describeOp: (op) => ({{ tool: 'other', args: op }}),
    commit: async (label, ops) => {{
      for (const op of ops) {{
        const h = window.HX.opHandlers[op.param];
        if (h && h.apply) h.apply(op, op.after);
        await window.HX.liveEngine.send(op, op.after);
      }}
    }},
  }},
}};

eval(fs.readFileSync({json.dumps(str(IO_JS))}, 'utf8'));
const IO = window.HX.ioRouting;

(async () => {{
  await IO.refreshHardwareInputs();

  // 1. Switching to 'port:system:capture_1' clears stale ch1 (system:capture_8) and connects ch0 exclusively
  await IO.setRouting(audioTrack, {{ audioFrom: 'port:system:capture_1' }}, 'Input 1');
  const afterPort1 = trackInputs.map((c) => c.slice());

  // 2. Switching back to 'default' (Ext. In) routes stereo hw pair, then 'none' disconnects ALL channels
  trackInputs = [['system:capture_7'], ['system:capture_8']];
  await IO.setRouting(audioTrack, {{ audioFrom: 'none' }}, 'No Input');
  const afterNone = trackInputs.map((c) => c.slice());

  // 3. Selecting 'resampling' when Master loopback is unavailable disconnects hw inputs (capture_8 never left live)
  //    and surfaces an honest engine-capability toast + rolls audioFrom to 'none'
  trackInputs = [['system:capture_7'], ['system:capture_8']];
  await IO.setRouting(audioTrack, {{ audioFrom: 'resampling' }}, 'Resample');
  const afterResampling = trackInputs.map((c) => c.slice());
  const resamplingState = IO.getState(audioTrack).audioFrom;

  // 4. MIDI To / MIDI Ch on Engine 0.5.0 without MIDI output tools gives honest feedback & never touches audio ch0
  const callsBeforeMidi = mcpCalls.length;
  await IO.setRouting(midiTrack, {{ midiTo: 'track:t3', midiChannel: '4' }}, 'MIDI Out');
  const callsAfterMidi = mcpCalls.slice(callsBeforeMidi);

  console.log(JSON.stringify({{
    afterPort1,
    afterNone,
    afterResampling,
    resamplingState,
    toasts,
    callsAfterMidi,
  }}));
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        res = _run_node(js)
        self.assertEqual(res["afterPort1"], [["system:capture_1"], []])
        self.assertEqual(res["afterNone"], [[], []])
        self.assertEqual(res["afterResampling"], [[], []])
        self.assertEqual(res["resamplingState"], "none")
        self.assertEqual(res["callsAfterMidi"], [])
        self.assertTrue(any("Resampling" in t for t in res["toasts"]), res["toasts"])
        self.assertTrue(any("can not send the notes on to" in t for t in res["toasts"]), res["toasts"])
        self.assertTrue(any("one MIDI channel for the whole track" in t for t in res["toasts"]), res["toasts"])

    def test_resampling_connects_master_when_sends_only_and_midi_out_tools_used_when_present(self):
        js = f"""
const fs = require('fs');
const listeners = {{}};
const mcpCalls = [];
let trackInputs = [['system:capture_7'], ['system:capture_8']];

function makeEl(tag, attrs, ...children) {{
  const el = {{
    tag, attrs: attrs || {{}}, children: [], value: '', selected: false,
    append(...xs) {{ for (const x of xs) if (x != null) this.children.push(x); }},
    addEventListener(ev, fn) {{ this['on_' + ev] = fn; }},
  }};
  el.append(...children);
  return el;
}}

const audioTrack = {{ id: 't1', name: 'Vox', kind: 'audio', real: true, isMaster: false, isReturn: false }};
const midiTrack = {{ id: 't2', name: 'Keys', kind: 'midi', real: true, isMaster: false, isReturn: false }};
const midiTrack2 = {{ id: 't3', name: 'Synth', kind: 'midi', real: true, isMaster: false, isReturn: false }};
const masterTrack = {{ id: 'm', name: 'Master', kind: 'audio', real: true, isMaster: true, isReturn: false }};
const allTracks = [audioTrack, midiTrack, midiTrack2, masterTrack];
const tools = [
  'track_get_io', 'track_connect_input', 'track_disconnect_input',
  'route_connect_output', 'route_disconnect_output',
  'midi_track_connect_output', 'midi_track_disconnect_output', 'midi_track_set_channel',
];

global.localStorage = {{ _m: {{}}, getItem() {{ return null; }}, setItem() {{}} }};
global.window = {{
  HX: {{
    S: {{ session: {{ tracks: [audioTrack, midiTrack, midiTrack2], returns: [], master: masterTrack }} }},
    h: makeEl,
    track: (id) => allTracks.find((x) => x.id === id) || null,
    on: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    emit: (ev, arg) => {{ (listeners[ev] || []).forEach((fn) => fn(arg)); }},
    log: () => {{}},
    toast: () => {{}},
    mcp: {{
      connected: true,
      tools,
      has: (name) => tools.includes(name),
      call: async (tool, args) => {{
        mcpCalls.push({{ tool, args }});
        if (tool === 'track_get_io') {{
          return {{ trackId: args.track_id, inputs: trackInputs.map((c) => c.slice()), outputs: [['hypnomix:Master/audio_in 1'], ['hypnomix:Master/audio_in 2']] }};
        }}
        if (tool === 'track_disconnect_input') {{
          const ch = typeof args.channel === 'number' ? args.channel : 0;
          trackInputs[ch] = [];
          return {{ ok: true }};
        }}
        if (tool === 'track_connect_input') {{
          const ch = typeof args.channel === 'number' ? args.channel : 0;
          trackInputs[ch] = [args.port];
          return {{ ok: true }};
        }}
        return {{ ok: true }};
      }},
    }},
    liveEngine: {{ send: async () => ({{}}) }},
    describeOp: (op) => ({{ tool: 'other', args: op }}),
    commit: async (label, ops) => {{
      for (const op of ops) {{
        const h = window.HX.opHandlers[op.param];
        if (h && h.apply) h.apply(op, op.after);
        await window.HX.liveEngine.send(op, op.after);
      }}
    }},
  }},
}};

eval(fs.readFileSync({json.dumps(str(IO_JS))}, 'utf8'));
const IO = window.HX.ioRouting;

(async () => {{
  await IO.setRouting(audioTrack, {{ audioTo: 'sends-only', audioFrom: 'resampling' }}, 'Resample');
  const inputsAfterResample = trackInputs.map((c) => c.slice());
  const resampleState = IO.getState(audioTrack).audioFrom;

  await IO.setRouting(midiTrack, {{ midiTo: 'track:t3', midiChannel: '7' }}, 'MIDI Out');
  await IO.setRouting(midiTrack, {{ midiTo: 'none' }}, 'MIDI Off');

  console.log(JSON.stringify({{ inputsAfterResample, resampleState, mcpCalls }}));
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        res = _run_node(js)
        self.assertEqual(res["inputsAfterResample"], [["hypnomix:Master/audio_out 1"], ["hypnomix:Master/audio_out 2"]])
        self.assertEqual(res["resampleState"], "resampling")
        tool_names = [c["tool"] for c in res["mcpCalls"]]
        self.assertIn("midi_track_connect_output", tool_names)
        self.assertIn("midi_track_disconnect_output", tool_names)
        self.assertIn("midi_track_set_channel", tool_names)


if __name__ == "__main__":
    unittest.main()
