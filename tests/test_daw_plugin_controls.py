"""Tests for the plug-in device controls panel (r24-app-plugin-controls-panel):
engine_tools_shape.json entries, mock device/editor tools, knobs & bypass,
Open/Close window button when plugin_editor_state reports hasEditor=true,
hidden when hasEditor=false or when editor tools are absent from tools/list."""
import json
import unittest
from pathlib import Path

from tests.test_daw_keys import TRACKS, run_js

ROOT = Path(__file__).resolve().parent.parent
SHAPE = ROOT / "tests" / "data" / "engine_tools_shape.json"


class EngineToolsShapeHasEditorTools(unittest.TestCase):
    def test_plugin_control_and_editor_tools_present_in_shape(self):
        data = json.loads(SHAPE.read_text(encoding="utf-8"))
        names = {t["name"] for t in data["tools"]}
        for tool in (
            "plugin_get_description",
            "plugin_set_parameter_by_index_value",
            "plugin_editor_open",
            "plugin_editor_close",
            "plugin_editor_state",
        ):
            self.assertIn(tool, names, f"{tool} missing from engine_tools_shape.json")


class MockDeviceAndEditorTools(unittest.TestCase):
    def test_mock_device_tools(self):
        r = run_js(
            self,
            TRACKS
            + r"""
HX.track('a').devices.push(
  { id: 'd1', name: 'ACE EQ', kind: 'eq', on: true, hasEditor: true, params: [{ n: 'Low', v: 0, min: -12, max: 12, unit: 'dB' }] },
  { id: 'd2', name: 'hx Smooth', kind: 'hx', on: true, hasEditor: false, params: [{ n: 'Amount', v: 20, min: 0, max: 100, unit: '%' }] }
);
var out = {};
Promise.all([
  HX.mockDeviceTools.call('plugin_get_description', { id: 'a', pluginIndex: 0 }),
  HX.mockDeviceTools.call('plugin_set_parameter_by_index_value', { id: 'a', pluginIndex: 0, parameterIndex: 0, value: 3.5 }),
  HX.mockDeviceTools.call('plugin_editor_state', { id: 'a', pluginIndex: 0 }),
  HX.mockDeviceTools.call('plugin_editor_state', { id: 'a', pluginIndex: 1 }),
]).then(function (res) {
  out.descName = res[0].plugin.name;
  out.descParams = res[0].parameters.length;
  out.setVal = res[1].value;
  out.eqState0 = res[2];
  out.hxState0 = res[3];
  return HX.mockDeviceTools.call('plugin_editor_open', { id: 'a', pluginIndex: 0 });
}).then(function (opened) {
  out.opened = opened;
  return HX.mockDeviceTools.call('plugin_editor_close', { id: 'a', pluginIndex: 0 });
}).then(function (closed) {
  out.closed = closed;
  print(JSON.stringify(out));
});
""",
            ["store.js", "mock.js"],
        )
        self.assertEqual(r["descName"], "ACE EQ")
        self.assertEqual(r["descParams"], 1)
        self.assertEqual(r["setVal"], 3.5)
        self.assertTrue(r["eqState0"]["hasEditor"])
        self.assertFalse(r["eqState0"]["open"])
        self.assertFalse(r["hxState0"]["hasEditor"])
        self.assertTrue(r["opened"]["open"])
        self.assertFalse(r["closed"]["open"])


class DevicePanelEditorButton(unittest.TestCase):
    def test_open_close_button_and_runtime_tool_gating(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var devEl = document.createElement('div');
devEl.id = 'devices';
var devSub = document.createElement('span');
devSub.id = 'devSub';
document.body.append(devEl);
HX.$ = function (s) { return s === '#devices' ? devEl : s === '#devSub' ? devSub : null; };
HX.$$ = function (s, root) { return (root || devEl).querySelectorAll(s); };
HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
HX.fitCanvas = function () { return { clearRect: function () {}, beginPath: function () {}, moveTo: function () {}, lineTo: function () {}, stroke: function () {}, fill: function () {}, closePath: function () {}, fillText: function () {}, setLineDash: function () {} }; };
HX.css = function () { return '#aaa'; };
HX.prefs = { get: function (k, d) { return d; }, set: function () {} };
var requestAnimationFrame = function () {};
HX.liveEngine = {};
HX.mcp = { connected: false, tools: [], has: function (n) { return !this.tools.length || this.tools.includes(n); } };
HX.track('a').devices.push(
  { id: 'd1', name: 'ACE EQ', kind: 'eq', on: true, hasEditor: true, params: [{ n: 'Low', v: 0, min: -12, max: 12, unit: 'dB' }] },
  { id: 'd2', name: 'hx Smooth', kind: 'hx', on: true, hasEditor: false, params: [{ n: 'Amount', v: 20, min: 0, max: 100, unit: '%' }] }
);
HX.select('a');
HX.mountDevices();
var out = {};
Promise.all([
  HX.loadPluginEditorState(HX.track('a'), HX.track('a').devices[0], 0),
  HX.loadPluginEditorState(HX.track('a'), HX.track('a').devices[1], 1),
]).then(function () {
  var btns = devEl.all(function (el) { return el.cls.indexOf('dev-ed') >= 0; });
  out.btnCount = btns.length;
  out.btn0Di = btns[0] ? btns[0].attrs['data-editor-di'] : null;
  out.btn0TextBefore = btns[0] ? btns[0].kids.map(function (k) { return k.text || ''; }).join('') : '';
  out.knobCount = devEl.all(function (el) { return el.cls.indexOf('knob') >= 0; }).length;
  out.ledCount = devEl.all(function (el) { return el.cls.indexOf('led') >= 0; }).length;
  return HX.togglePluginEditor(HX.track('a'), HX.track('a').devices[0], 0);
}).then(function () {
  var btns = devEl.all(function (el) { return el.cls.indexOf('dev-ed') >= 0; });
  out.btn0TextOpen = btns[0] ? btns[0].kids.map(function (k) { return k.text || ''; }).join('') : '';
  return HX.togglePluginEditor(HX.track('a'), HX.track('a').devices[0], 0);
}).then(function () {
  var btns = devEl.all(function (el) { return el.cls.indexOf('dev-ed') >= 0; });
  out.btn0TextClosed = btns[0] ? btns[0].kids.map(function (k) { return k.text || ''; }).join('') : '';

  /* when connected to an engine without plugin_editor_state, hide the button */
  HX.mcp.connected = true;
  HX.mcp.tools = ['plugin_get_description', 'plugin_set_parameter_by_index_value'];
  HX.renderDevices();
  out.btnCountWhenMissing = devEl.all(function (el) { return el.cls.indexOf('dev-ed') >= 0; }).length;
  print(JSON.stringify(out));
});
""",
            ["store.js", "mock.js", "devices.js"],
        )
        self.assertEqual(r["btnCount"], 1)
        self.assertEqual(r["btn0Di"], "0")
        self.assertEqual(r["btn0TextBefore"], "Open window")
        self.assertEqual(r["btn0TextOpen"], "Close window")
        self.assertEqual(r["btn0TextClosed"], "Open window")
        self.assertEqual(r["knobCount"], 2)
        self.assertEqual(r["ledCount"], 2)
        self.assertEqual(r["btnCountWhenMissing"], 0)


class RealEngineStateWithoutHasEditor(unittest.TestCase):
    """The real engine answers plugin_editor_state with {ok, open, title, width, height} and no hasEditor."""
    def test_missing_hasEditor_is_unknown_and_a_refusal_hides_the_button(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var devEl = document.createElement('div');
devEl.id = 'devices';
var devSub = document.createElement('span');
devSub.id = 'devSub';
document.body.append(devEl);
HX.$ = function (s) { return s === '#devices' ? devEl : s === '#devSub' ? devSub : null; };
HX.$$ = function (s, root) { return (root || devEl).querySelectorAll(s); };
HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
HX.fitCanvas = function () { return { clearRect: function () {}, beginPath: function () {}, moveTo: function () {}, lineTo: function () {}, stroke: function () {}, fill: function () {}, closePath: function () {}, fillText: function () {}, setLineDash: function () {} }; };
HX.css = function () { return '#aaa'; };
HX.prefs = { get: function (k, d) { return d; }, set: function () {} };
var requestAnimationFrame = function () {};
HX.liveEngine = {};
HX.mcp = { connected: false, tools: [], has: function () { return true; } };
HX.toast = function (m) { HX._toast = m; };
var calls = [];
HX.mockDeviceTools.call = function (name, args) {
  calls.push(name + ':' + args.track + ':' + args.plugin);
  if (name === 'plugin_editor_state') return Promise.resolve({ ok: true, open: false, title: 'x', width: 0, height: 0 });
  return Promise.reject(new Error('this plug-in has no window; use its controls'));
};
HX.track('a').devices.push(
  { id: 'd1', name: 'ACE EQ', kind: 'eq', on: true, params: [{ n: 'Amount', v: 20, min: 0, max: 100, unit: '%' }] },
  { id: 'd2', name: 'hx Smooth', kind: 'hx', on: true, params: [{ n: 'Amount', v: 20, min: 0, max: 100, unit: '%' }] },
  { id: 'p2:Hypnomix Probe', name: 'Hypnomix Probe', kind: 'plugin', on: true, params: [], outs: [], real: true, index: 2 }
);
HX.select('a');
HX.mountDevices();
var out = {};
function n() { return devEl.all(function (el) { return el.cls.indexOf('dev-ed') >= 0; }).length; }
Promise.all([
  HX.loadPluginEditorState(HX.track('a'), HX.track('a').devices[0], 0),
  HX.loadPluginEditorState(HX.track('a'), HX.track('a').devices[1], 1),
  HX.loadPluginEditorState(HX.track('a'), HX.track('a').devices[2], 2),
]).then(function () {
  out.before = n();
  out.probe = HX.track('a').devices[2]._editor;
  return HX.togglePluginEditor(HX.track('a'), HX.track('a').devices[0], 0);
}).then(function () {
  out.after = n();
  out.toast = HX._toast;
  out.calls = calls;
  print(JSON.stringify(out));
});
""",
            ["store.js", "mock.js", "devices.js"],
        )
        self.assertEqual(r["before"], 1)          # the plug-in shows it, the HypnoMix device does not
        self.assertFalse(r["probe"]["hasEditor"])  # an engine device by its real name, before its maker is read
        self.assertEqual(r["after"], 0)           # the refusal hides it
        self.assertIn("no window", r["toast"])
        self.assertIn("plugin_editor_open:a:0", r["calls"])


if __name__ == "__main__":
    unittest.main()
