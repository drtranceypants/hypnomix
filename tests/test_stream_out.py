"""Tests for the Mixer's Streaming output (hypnomix/app/daw/js/streamout.js) with a mock engine."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
STREAM_JS = ROOT / "js" / "streamout.js"
WIKI_DAW = ROOT.parent / "wiki" / "articles" / "18-daw.html"


def run_node(script):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    src = f"""
global.window = {{}};
global.localStorage = {{ _d: {{}}, getItem(k) {{ return this._d[k] || null; }}, setItem(k, v) {{ this._d[k] = String(v); }} }};
require({json.dumps(str(STREAM_JS))});
const S = window.HX.streamOut;
(async () => {{
{script}
}})().catch((e) => {{ console.error(e && e.stack || e); process.exit(1); }});
"""
    p = subprocess.run([node, "-e", src], capture_output=True, text=True, encoding="utf-8", check=False, timeout=_timeouts.scaled(120))
    if p.returncode != 0:
        raise AssertionError(f"node failed ({p.returncode}):\nSTDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}")
    return json.loads(p.stdout)


class StreamOutLogic(unittest.TestCase):
    def test_add_and_remove_mock_engine(self):
        out = run_node("""
const calls = [];
const HX = window.HX;
HX.S = { session: { tracks: [], returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, sends: [] } } };
HX.liveEngine = {
  plugins: [
    { pluginId: 'hx-probe-1', name: 'HypnoMix Probe', creator: 'HypnoMix', isEffect: true, isInstrument: false },
    { pluginId: 'hx-lim-1', name: 'HypnoMix Limiter', creator: 'HypnoMix', isEffect: true, isInstrument: false },
  ],
  async refresh() {
    if (!HX.S.session.returns.some((r) => r.id === 'bus-stream')) {
      HX.S.session.returns.push({ id: 'bus-stream', name: 'Stream', isReturn: true, real: true, faderDb: 0, devices: [], sends: [], meter: { pk: -120 } });
    }
    HX.S.session.master.sends = [{ index: 0, name: 'Stream', targetId: 'bus-stream', db: 0, postFader: true }];
  },
};
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) {
    calls.push([name, args]);
    if (name === 'io_list_hardware') return { outputs: ['system:playback_1', 'system:playback_2', 'system:playback_3', 'system:playback_4'] };
    if (name === 'buses_add') return { id: 'bus-stream' };
    if (name === 'track_get_io') return { trackId: args.track_id, inputs: [[], []], outputs: [['system:playback_1'], ['system:playback_2']] };
    if (name === 'plugin_add_by_plugin_id') return { pluginIndex: args.pluginId === 'hx-lim-1' ? 1 : 0 };
    if (name === 'plugin_get_description') return { parameters: [{ index: 2, label: 'Ceiling', isControl: true, isInput: true, isHidden: false }] };
    return {};
  },
};
const bus = await S.add();
const addedCalls = calls.slice();
const busAfterAdd = !!S.findBus();
const masterFaderAfterAdd = HX.S.session.master.faderDb;
await S.routeBusOutput(bus, { id: 'out:1-2', label: 'Outputs 1–2', ports: ['system:playback_1', 'system:playback_2'] });
const removed = await S.remove();
console.log(JSON.stringify({ addedCalls, calls, busAfterAdd, masterFaderAfterAdd, removed }));
""")
        self.assertTrue(out["busAfterAdd"])
        self.assertEqual(out["masterFaderAfterAdd"], 0)
        names = [c[0] for c in out["addedCalls"]]
        self.assertIn("io_list_hardware", names)
        self.assertIn("buses_add", names)
        self.assertNotIn("track_add_send", names)
        self.assertIn("route_connect_output", names)
        self.assertIn("plugin_add_by_plugin_id", names)
        self.assertIn("plugin_set_parameter_by_index_value", names)
        # Verify order: Stream output moved off Master (exclusive: true) BEFORE Master connects to Stream (exclusive: false)
        add_route_calls = [c[1] for c in out["addedCalls"] if c[0] == "route_connect_output"]
        self.assertEqual(len(add_route_calls), 4)
        self.assertTrue(all(c["route_id"] == "bus-stream" and c["exclusive"] is True for c in add_route_calls[:2]))
        # Master plays to outputs 1-2, so the Stream bus goes to 3-4
        self.assertEqual([c["port"] for c in add_route_calls[:2]], ["system:playback_3", "system:playback_4"])
        self.assertTrue(all(c["route_id"] == "m" and c["exclusive"] is False for c in add_route_calls[2:]))
        self.assertEqual([c["port"] for c in add_route_calls[2:]], ["hypnomix:Stream/audio_in 1", "hypnomix:Stream/audio_in 2"])
        self.assertEqual(sorted({c["channel"] for c in add_route_calls[:2]}), [0, 1])
        self.assertEqual(sorted({c["channel"] for c in add_route_calls[2:]}), [0, 1])
        hw = [c[1] for c in out["calls"] if c[0] == "io_list_hardware"]
        self.assertEqual(hw[0], {"direction": "output"})
        # Verify limiter ceiling set to -1 dBTP
        ceil_calls = [c[1] for c in out["addedCalls"] if c[0] == "plugin_set_parameter_by_index_value"]
        self.assertEqual(ceil_calls[0]["value"], -1)
        # Verify clean remove: disconnects Master output from Stream before track_remove
        self.assertTrue(out["removed"])
        all_names = [c[0] for c in out["calls"]]
        self.assertIn("route_disconnect_output", all_names)
        self.assertIn("track_remove", all_names)
        disc_calls = [c[1] for c in out["calls"] if c[0] == "route_disconnect_output"]
        self.assertEqual(len(disc_calls), 2)
        self.assertTrue(all(c["route_id"] == "m" for c in disc_calls))
        self.assertEqual([c["port"] for c in disc_calls], ["hypnomix:Stream/audio_in 1", "hypnomix:Stream/audio_in 2"])
        self.assertLess(all_names.index("route_disconnect_output"), all_names.index("track_remove"))

    def test_real_engine_shapes_prefix_and_numbered_name(self):
        out = run_node("""
const calls = [];
const HX = window.HX;
HX.S = { session: { tracks: [], returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, sends: [] } } };
HX.liveEngine = { plugins: [], async refresh() { HX.S.session.returns.push({ id: '9', name: 'Stream 2', isReturn: true, real: true, devices: [], sends: [], meter: { pk: -120 } }); } };
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) {
    calls.push([name, args]);
    if (name === 'io_list_hardware') return { ports: [{ port: 'system:playback_1', channel: 0 }, { port: 'system:playback_2', channel: 1 }] };
    if (name === 'buses_add') return { created: { count: 1, routes: [{ id: '9', name: 'Stream 2' }] } };
    if (name === 'route_connect_output' && args.route_id === '9') return { previous: ['eng:Master/audio_in ' + (args.channel + 1)] };
    return {};
  },
};
await S.add();
const busFound = !!S.findBus();
await S.remove.call(null);
console.log(JSON.stringify({ calls, busFound }));
""")
        self.assertTrue(out["busFound"])
        m = [c[1]["port"] for c in out["calls"] if c[0] == "route_connect_output" and c[1]["route_id"] == "m"]
        self.assertEqual(m, ["eng:Stream 2/audio_in 1", "eng:Stream 2/audio_in 2"])
        self.assertTrue(any(c[0] == "track_remove" and c[1]["track_id"] == "9" for c in out["calls"]))

    def test_no_free_output_pair_adds_nothing(self):
        out = run_node("""
const calls = [];
const HX = window.HX;
HX.S = { session: { tracks: [], returns: [], master: { id: '5', name: 'Master', isMaster: true, faderDb: 0, sends: [] } } };
HX.liveEngine = { plugins: [], async refresh() {} };
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) {
    calls.push([name, args]);
    if (name === 'io_list_hardware') return { ports: [{ port: 'system:playback_1', channel: 0 }, { port: 'system:playback_2', channel: 1 }] };
    if (name === 'track_get_io') return { trackId: '5', inputs: [[], []], outputs: [['system:playback_1'], ['system:playback_2']] };
    return {};
  },
};
let err = null;
try { await S.add(); } catch (e) { err = e.message; }
console.log(JSON.stringify({ err, names: calls.map((c) => c[0]), io: calls.filter((c) => c[0] === 'track_get_io').map((c) => c[1]) }));
""")
        self.assertIn("pair of its own", out["err"])
        self.assertNotIn("buses_add", out["names"])
        self.assertEqual(out["io"], [{"track_id": "5"}])

    def test_remove_asks_first_and_failed_add_leaves_no_bus(self):
        out = run_node("""
const calls = [];
const HX = window.HX;
HX.S = { session: { tracks: [{ id: 't1', name: 'Stream', kind: 'audio', sends: [] }], returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, sends: [] } } };
const trackNamedStream = S.isStreamBus(HX.S.session.tracks[0]);
HX.liveEngine = { plugins: [], async refresh() {} };
HX.mcp = {
  connected: true,
  has: () => true,
  async call(name, args) {
    calls.push([name, args]);
    if (name === 'io_list_hardware') return { ports: [{ port: 'hw:out1', channel: 0 }, { port: 'hw:out2', channel: 1 }] };
    if (name === 'buses_add') return { created: [] };
    if (name === 'tracks_list') return { tracks: [{ id: '77', name: 'Stream' }] };
    if (name === 'track_get_io') return { trackId: '77', name: 'Stream', inputs: [[], []], outputs: [] };
    if (name === 'route_connect_output' && args.route_id === 'm') throw new Error('Feedback loop refused');
    return {};
  },
};
let err = null;
try { await S.add(); } catch (e) { err = e.message; }
const rollback = calls.filter((c) => c[0] === 'track_remove').map((c) => c[1]);
HX.S.session.returns.push({ id: '77', name: 'Stream', isReturn: true, real: true, sends: [], devices: [], meter: { pk: -120 } });
calls.length = 0;
let asked = 0;
HX.confirm = async () => { asked++; return false; };
const removed = await S.remove();
console.log(JSON.stringify({ trackNamedStream, err, rollback, asked, removed, callsAfterNo: calls.length }));
""")
        self.assertFalse(out["trackNamedStream"])
        self.assertIn("Feedback loop", out["err"])
        self.assertEqual(out["rollback"], [{"track_id": "77", "confirm": True}])
        self.assertEqual(out["asked"], 1)
        self.assertFalse(out["removed"])
        self.assertEqual(out["callsAfterNo"], 0)

    def test_routing_picks_parse_hardware_pairs(self):
        out = run_node("""
const p1 = S.parseHardwarePairs({ outputs: ['hw:1', 'hw:2', 'hw:3', 'hw:4'] });
const p2 = S.parseHardwarePairs([{ id: 'main', label: 'Main 1-2', ports: ['a', 'b'] }]);
const p3 = S.parseHardwarePairs({});
const p4 = S.parseHardwarePairs({ direction: 'output', ports: [{ port: 'hw:o1', channel: 0 }, { port: 'hw:o2', channel: 1 }] });
console.log(JSON.stringify({ p1, p2, p3, p4 }));
""")
        self.assertEqual(len(out["p1"]), 2)
        self.assertEqual(out["p1"][1]["ports"], ["hw:3", "hw:4"])
        self.assertEqual(out["p2"][0]["label"], "Main 1-2")
        self.assertEqual(len(out["p3"]), 2)
        self.assertEqual(out["p4"][0]["ports"], ["hw:o1", "hw:o2"])

    def test_hidden_on_an_engine_without_the_routing_tools(self):
        out = run_node("""
const HX = window.HX;
HX.mcp = { connected: false, tools: [], has(n) { return !this.tools.length || this.tools.includes(n); } };
const offline = S.available();
HX.mcp.connected = true; HX.mcp.tools = ['plugin_add', 'track_get_io'];
const without = S.available();
HX.mcp.tools = ['io_list_hardware', 'buses_add', 'route_connect_output', 'route_disconnect_output'];
const withTools = S.available();
console.log(JSON.stringify({ offline, without, withTools }));
""")
        self.assertEqual(out, {"offline": True, "without": False, "withTools": True})
        mixer = (ROOT / "js" / "mixer.js").read_text(encoding="utf-8")
        self.assertIn("HX.streamOut.available()", mixer)

    def test_meter_text_probe_stream_and_fallback(self):
        out = run_node("""
const tProbe = {
  devices: [{ name: 'HypnoMix Probe', outs: [
    { name: 'Short-term LUFS', unit: 'LUFS', v: -14.2 },
    { name: 'Integrated LUFS', unit: 'LUFS', v: -15.1 },
  ] }],
  _loud: { corr: 0.91 },
  meter: { pk: -2.0 },
};
const tStream = { devices: [], _loud: { s: -16.0, i: -16.4, corr: 0.85 }, meter: { pk: -3.0 } };
const tFallback = { devices: [], meter: { pk: -6.4 } };
const tLiveProbe = { devices: [{ name: 'Hypnomix Probe', outs: [{ n: 'Short-term LUFS', v: -13.0 }, { n: 'Integrated LUFS', v: -13.5 }] }], meter: { pk: -1.5 } };
console.log(JSON.stringify({
  probe: S.formatMeterText(S.readLoudness(tProbe)),
  stream: S.formatMeterText(S.readLoudness(tStream)),
  fallback: S.formatMeterText(S.readLoudness(tFallback)),
  liveProbe: S.formatMeterText(S.readLoudness(tLiveProbe)),
  both: S.formatMeterText(S.readLoudness(Object.assign({}, tLiveProbe, { _loud: tStream._loud }))),
}));
""")
        self.assertIn("S -14.2 · I -15.1 LUFS", out["probe"])
        self.assertIn("C +0.91", out["probe"])
        self.assertIn("S -16.0 · I -16.4 LUFS", out["stream"])
        self.assertIn("Level -6.4 dBFS", out["fallback"])
        self.assertIn("LUFS not available", out["fallback"])
        self.assertIn("S -13.0 · I -13.5 LUFS", out["liveProbe"])   # live.js readings carry the label as n
        self.assertIn("S -16.0 · I -16.4 LUFS", out["both"])        # the stream (after the fader) wins over the Probe

    def test_target_maths_and_no_gain_riding(self):
        out = run_node("""
const over = S.targetDelta({ lufsAvailable: true, shortTerm: -11.7, integrated: -12.0 }, -14);
const under = S.targetDelta({ lufsAvailable: true, shortTerm: -18.5, integrated: -19.0 }, -16);
const onTgt = S.targetDelta({ lufsAvailable: true, shortTerm: -23.2, integrated: -23.0 }, -23);
const noLufs = S.targetDelta({ lufsAvailable: false, peakDb: -5.0 }, -14);
console.log(JSON.stringify({ over, under, onTgt, noLufs }));
""")
        self.assertEqual(out["over"]["state"], "over")
        self.assertEqual(out["over"]["text"], "+2.3 dB over -14 LUFS")
        self.assertEqual(out["under"]["state"], "under")
        self.assertEqual(out["under"]["text"], "-2.5 dB under -16 LUFS")
        self.assertEqual(out["onTgt"]["state"], "on")
        self.assertEqual(out["onTgt"]["text"], "On target (-23 LUFS)")
        self.assertFalse(out["noLufs"]["ok"])
        self.assertIn("LUFS not available", out["noLufs"]["text"])

    def test_wiki_and_page_wiring(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('src="js/streamout.js"', html)
        wiki = WIKI_DAW.read_text(encoding="utf-8")
        self.assertIn("Streaming output.", wiki)
        self.assertIn("LUFS not available", wiki)


if __name__ == "__main__":
    unittest.main()
