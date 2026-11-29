"""HypnoMix Studio Parallel Audio Effect Rack Chains UI tests."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_daw_plugins import HARNESS

REPO = Path(__file__).resolve().parent.parent
APP = REPO / "hypnomix" / "app" / "daw"


def read(rel):
    return (APP / rel).read_text(encoding="utf-8")


def run_rack_js(testcase, body):
    run = _jscheck.need_runner(testcase)
    src = HARNESS + read("js/racks.js") + "\n" + body
    with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
        f = Path(tmp) / "check.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(run + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    testcase.assertEqual(r.returncode, 0, r.stderr[-2000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


class ParallelRackWiring(unittest.TestCase):
    def test_index_loads_racks_before_devices(self):
        html = read("index.html")
        racks_pos = html.index('<script src="js/racks.js"></script>')
        dev_pos = html.index('<script src="js/devices.js"></script>')
        self.assertLess(racks_pos, dev_pos)

    def test_devices_wires_chains_toggle_and_panel(self):
        dev = read("js/devices.js")
        self.assertIn("button.rack-chains-toggle", dev)
        self.assertIn("HX.racks.toggleOpen(t)", dev)
        self.assertIn("HX.racks.renderPanel(t)", dev)

    def test_css_has_parallel_rack_styles(self):
        css = read("css/app.css")
        for sel in (
            ".rack-chains-toggle",
            ".rack-chains-panel",
            ".rack-chain-row",
            ".rack-mute.on",
            ".rack-solo.on",
            ".rack-add-chain",
        ):
            self.assertIn(sel, css)

    def test_docs_and_wiki_document_parallel_rack_chains(self):
        wiki = (REPO / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        app_md = (REPO / "docs" / "APP.md").read_text(encoding="utf-8")
        self.assertIn("Parallel audio effect rack chains", wiki)
        self.assertIn("parallel audio effect racks", app_md)


class ParallelRackDemoBehavior(unittest.TestCase):
    def test_demo_mode_defaults_add_remove_and_controls(self):
        out = run_rack_js(self, r"""
HX.mcp = { connected: false, has: function () { return false; } };
var logs = [];
var events = [];
var renders = 0;
HX.log = function (k, m) { logs.push([k, m]); };
HX.emit = function (ev, data) { events.push([ev, data]); };
HX.renderDevices = function () { renders++; };

var t = { id: 't1', name: 'Drums', devices: [] };
var supported = HX.racks.isSupported(t);
var rack = HX.racks.ensure(t);
var initialNames = rack.chains.map(function (c) { return c.name; });
var open1 = HX.racks.toggleOpen(t);
var added = HX.racks.addChain(t, 'Crush');
HX.racks.setMute(t, 'dry', true);
HX.racks.setSolo(t, 'wet', true);
HX.racks.setGainDb(t, 'wet', 99);     // clamps to +12
HX.racks.setGainDb(t, 'dry', -99);    // clamps to -60
HX.racks.setPan(t, 'wet', 2.5);       // clamps to +1
HX.racks.setPan(t, 'dry', -0.5);

var audDry = HX.racks.effectiveAudible(t.rack.chains, t.rack.chains[0]);
var audWet = HX.racks.effectiveAudible(t.rack.chains, t.rack.chains[1]);
var audCrush = HX.racks.effectiveAudible(t.rack.chains, t.rack.chains[2]);

var removedCrush = HX.racks.removeChain(t, added.id);
var removedWet = HX.racks.removeChain(t, 'wet');
var removedLast = HX.racks.removeChain(t, 'dry'); // refused: last chain

print(JSON.stringify({
  supported: supported,
  initialNames: initialNames,
  open1: open1,
  isOpen: HX.racks.isOpen(t),
  addedName: added.name,
  dryGain: t.rack.chains[0].gainDb,
  dryPan: t.rack.chains[0].pan,
  aud: [audDry, audWet, audCrush],
  removed: [removedCrush, removedWet, removedLast],
  remaining: t.rack.chains.length,
  renders: renders,
  mockLogCount: logs.length,
  fmt: [HX.racks.formatGain(0), HX.racks.formatGain(3.5), HX.racks.formatGain(-60), HX.racks.formatPan(0), HX.racks.formatPan(-0.5), HX.racks.formatPan(1)]
}));
""")
        self.assertTrue(out["supported"])
        self.assertEqual(out["initialNames"], ["Dry", "Wet"])
        self.assertTrue(out["open1"])
        self.assertTrue(out["isOpen"])
        self.assertEqual(out["addedName"], "Crush")
        self.assertEqual(out["dryGain"], -60)
        self.assertEqual(out["dryPan"], -0.5)
        self.assertEqual(out["aud"], [False, True, False])
        self.assertEqual(out["removed"], [True, True, False])
        self.assertEqual(out["remaining"], 1)
        self.assertGreaterEqual(out["renders"], 8)
        self.assertGreaterEqual(out["mockLogCount"], 7)
        self.assertEqual(out["fmt"], ["0.0 dB", "+3.5 dB", "-inf dB", "C", "L50", "R100"])


class ParallelRackLiveEngineWiring(unittest.TestCase):
    def test_native_rack_tools_called_when_available(self):
        out = run_rack_js(self, r"""
var calls = [];
var tools = ['rack_add_chain', 'rack_set_chain_mute', 'rack_set_chain_solo', 'rack_set_chain_gain', 'rack_set_chain_pan'];
HX.mcp = {
  connected: true,
  has: function (n) { return tools.indexOf(n) >= 0; },
  call: function (n, args) { calls.push([n, args]); return Promise.resolve({}); }
};
var t = { id: '42', name: 'Vox', devices: [] };
HX.racks.ensure(t);
HX.racks.addChain(t, 'Air');
HX.racks.setMute(t, 'dry', true);
HX.racks.setSolo(t, 'wet', true);
HX.racks.setGainDb(t, 'wet', -3);
HX.racks.setPan(t, 'wet', 0.25);
print(JSON.stringify({ supported: HX.racks.isSupported(t), calls: calls }));
""")
        self.assertTrue(out["supported"])
        names = [c[0] for c in out["calls"]]
        self.assertEqual(
            names,
            ["rack_add_chain", "rack_set_chain_mute", "rack_set_chain_solo", "rack_set_chain_gain", "rack_set_chain_pan"],
        )

    def test_bus_send_fallback_called_when_native_rack_tools_absent(self):
        out = run_rack_js(self, r"""
var calls = [];
var tools = ['track_set_send_level_db', 'track_set_mute', 'track_set_solo', 'track_set_pan'];
HX.mcp = {
  connected: true,
  has: function (n) { return tools.indexOf(n) >= 0; },
  call: function (n, args) { calls.push([n, args]); return Promise.resolve({}); }
};
var t = { id: '10', name: 'Bass', devices: [] };
HX.racks.ensure(t);
t.rack.chains[1].busId = '99';
HX.racks.setMute(t, 'wet', true);
HX.racks.setSolo(t, 'wet', true);
HX.racks.setGainDb(t, 'wet', -4.5);
HX.racks.setPan(t, 'wet', -0.4);
print(JSON.stringify({ supported: HX.racks.isSupported(t), calls: calls }));
""")
        self.assertTrue(out["supported"])
        names = [c[0] for c in out["calls"]]
        self.assertEqual(names, ["track_set_mute", "track_set_solo", "track_set_send_level_db", "track_set_pan"])


if __name__ == "__main__":
    unittest.main()
