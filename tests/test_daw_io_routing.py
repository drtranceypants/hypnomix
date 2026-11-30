"""Unit tests for Ableton Live 12 style Mixer I/O Routing Matrix (HX.ioRouting)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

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
        check=True,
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


if __name__ == "__main__":
    unittest.main()
