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

    def test_engine_050_rack_tools_hydrate_create_set_and_delete(self):
        out = run_rack_js(self, r"""
var calls = [];
var tools = ['rack_create', 'rack_list', 'rack_set', 'rack_delete'];
HX.mcp = {
  connected: true,
  has: function (n) { return tools.indexOf(n) >= 0; },
  call: function (n, args) {
    calls.push([n, args]);
    if (n === 'rack_list') {
      return Promise.resolve({
        racks: [
          { rack_id: 'rk_1', track_id: '42', name: 'Dry', enabled: true, plugin_indices: [0] },
          { rack_id: 'rk_2', track_id: '42', name: 'Wet Crush', enabled: false, plugin_indices: [1] }
        ]
      });
    }
    if (n === 'rack_create') {
      return Promise.resolve({ rack_id: 'rk_3' });
    }
    return Promise.resolve({ ok: true });
  }
};
var t = { id: '42', name: 'Vox', real: true, devices: [{ real: true, index: 0 }, { real: true, index: 1 }] };
HX.racks.hydrateTrack(t).then(function () {
  var hydrated = t.rack.chains.map(function (c) { return [c.id, c.name, c.mute]; });
  var added = HX.racks.addChain(t, 'Air', { pluginIndices: [1] });
  return added._creatingPromise.then(function () {
    var addedRackId = added.rackId;
    HX.racks.setMute(t, 'rk_1', true);
    HX.racks.setSolo(t, 'rk_2', true);
    HX.racks.setGainDb(t, added.id, -60);
    HX.racks.setPan(t, added.id, 0.5);
    HX.racks.removeChain(t, added.id);
    return Promise.resolve();
  }).then(function () {
    print(JSON.stringify({
      supported: HX.racks.isSupported(t),
      hasEngine: HX.racks.hasEngineRackTools(),
      hasLegacy: HX.racks.hasLegacyRackTools(),
      hydrated: hydrated,
      calls: calls
    }));
  });
});
""")
        self.assertTrue(out["supported"])
        self.assertTrue(out["hasEngine"])
        self.assertFalse(out["hasLegacy"])
        self.assertEqual(out["hydrated"], [["rk_1", "Dry", False], ["rk_2", "Wet Crush", True]])
        names = [c[0] for c in out["calls"]]
        self.assertEqual(names[0], "rack_list")
        self.assertIn("rack_create", names)
        self.assertIn("rack_set", names)
        self.assertIn("rack_delete", names)
        create_call = next(c[1] for c in out["calls"] if c[0] == "rack_create")
        self.assertEqual(create_call, {"track_id": "42", "name": "Air", "plugin_indices": [1]})
        delete_call = next(c[1] for c in out["calls"] if c[0] == "rack_delete")
        self.assertEqual(delete_call, {"rack_id": "rk_3", "keep_plugins": True, "confirm": True})
        set_calls = [c[1] for c in out["calls"] if c[0] == "rack_set"]
        self.assertTrue(all(set(sc.keys()) == {"rack_id", "enabled"} for sc in set_calls), set_calls)

    def test_rack_create_failure_rolls_back_local_chain(self):
        out = run_rack_js(self, r"""
var toasts = [];
var renders = 0;
HX.toast = function (m) { toasts.push(m); };
HX.renderDevices = function () { renders++; };
HX.mcp = {
  connected: true,
  has: function (n) { return n === 'rack_create' || n === 'rack_list'; },
  call: function (n) {
    if (n === 'rack_create') return Promise.reject(new Error('Need at least one plugin'));
    return Promise.resolve({ racks: [] });
  }
};
var t = { id: '42', name: 'Vox', real: true, devices: [] };
HX.racks.ensure(t);
var beforeLen = t.rack.chains.length;
var added = HX.racks.addChain(t, 'Fail');
added._creatingPromise.then(function () {
  print(JSON.stringify({
    beforeLen: beforeLen,
    afterLen: t.rack.chains.length,
    names: t.rack.chains.map(function (c) { return c.name; }),
    toasts: toasts,
    renders: renders
  }));
});
""")
        self.assertEqual(out["beforeLen"], 2)
        self.assertEqual(out["afterLen"], 2)
        self.assertEqual(out["names"], ["Dry", "Wet"])
        self.assertTrue(any("Need at least one plugin" in t for t in out["toasts"]))
        self.assertGreaterEqual(out["renders"], 2)

    def test_remove_chain_rolls_back_on_rack_delete_failure(self):
        out = run_rack_js(self, r"""
var toasts = [];
var events = [];
var renders = 0;
HX.toast = function (m) { toasts.push(m); };
HX.emit = function (ev, data) { events.push([ev, data]); };
HX.renderDevices = function () { renders++; };
HX.mcp = {
  connected: true,
  has: function (n) { return ['rack_create', 'rack_list', 'rack_set', 'rack_delete'].indexOf(n) >= 0; },
  call: function (n) {
    if (n === 'rack_delete') return Promise.reject(new Error('engine refused delete'));
    return Promise.resolve({});
  }
};
var t = {
  id: '42', name: 'Synth', real: true, devices: [],
  rack: {
    open: true, _hydrated: true,
    chains: [
      { id: 'c1', rackId: 'rk1', name: 'Dry', mute: false, solo: false, gainDb: 0, pan: 0 },
      { id: 'c2', rackId: 'rk2', name: 'Wet', mute: false, solo: false, gainDb: 0, pan: 0 }
    ]
  }
};
HX.racks.removeChain(t, 'c2');
Promise.resolve().then(function () { return new Promise(function (r) { setTimeout(r, 20); }); }).then(function () {
  print(JSON.stringify({
    remaining: t.rack.chains.map(function (c) { return c.id; }),
    toasts: toasts,
    events: events.map(function (e) { return [e[0], e[1] && e[1].action, e[1] && e[1].chain && e[1].chain.id]; }),
    renders: renders
  }));
});
""")
        self.assertEqual(out["remaining"], ["c1", "c2"])
        self.assertTrue(any("engine refused delete" in m for m in out["toasts"]))
        self.assertIn(["rack-change", "rollback", "c2"], out["events"])
        self.assertGreaterEqual(out["renders"], 2)

    def test_remove_chain_skips_rack_delete_when_inflight_rack_create_fails(self):
        out = run_rack_js(self, r"""
var deleteCalls = [];
var toasts = [];
var rejectCreate = null;
var resolveCreate = null;
HX.toast = function (m) { toasts.push(m); };
HX.mcp = {
  connected: true,
  has: function (n) { return ['rack_create', 'rack_list', 'rack_set', 'rack_delete'].indexOf(n) >= 0; },
  call: function (n, args) {
    if (n === 'rack_create') {
      return new Promise(function (res, rej) { resolveCreate = res; rejectCreate = rej; });
    }
    if (n === 'rack_delete') {
      deleteCalls.push(args);
      return Promise.resolve({ ok: true });
    }
    return Promise.resolve({});
  }
};
var t = {
  id: '42', name: 'Synth', real: true, devices: [],
  rack: {
    open: true, _hydrated: true,
    chains: [
      { id: 'c1', rackId: 'rk1', name: 'Dry', mute: false, solo: false, gainDb: 0, pan: 0 },
      { id: 'c2', rackId: 'rk2', name: 'Wet', mute: false, solo: false, gainDb: 0, pan: 0 }
    ]
  }
};
var failing = HX.racks.addChain(t, 'FailInflight');
HX.racks.removeChain(t, failing.id);
rejectCreate(new Error('plugin required'));
new Promise(function (r) { setTimeout(r, 20); }).then(function () {
  var afterFail = {
    deleteCount: deleteCalls.length,
    chains: t.rack.chains.map(function (c) { return c.id; }),
  };
  var succeeding = HX.racks.addChain(t, 'OkInflight');
  HX.racks.removeChain(t, succeeding.id);
  resolveCreate({ rack_id: 'rk_99' });
  return new Promise(function (r) { setTimeout(r, 20); }).then(function () {
    print(JSON.stringify({
      afterFail: afterFail,
      deleteCallsAfterOk: deleteCalls,
      chainsAfterOk: t.rack.chains.map(function (c) { return c.id; }),
    }));
  });
});
""")
        self.assertEqual(out["afterFail"]["deleteCount"], 0)
        self.assertEqual(out["afterFail"]["chains"], ["c1", "c2"])
        self.assertEqual(out["deleteCallsAfterOk"], [{"rack_id": "rk_99", "keep_plugins": True, "confirm": True}])
        self.assertEqual(out["chainsAfterOk"], ["c1", "c2"])


if __name__ == "__main__":
    unittest.main()
