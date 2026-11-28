"""Tests for calm plug-in crash / scan-failure / watchdog-bypass notices
(r24-app-plugin-crash-message): engine_tools_shape.json entries, mock tools,
once-per-plugin calm dialog with Keep it off / Try again (blocklist remove + rescan),
runtime hiding when tools are absent, and engine-stopped message naming last plug-in."""
import json
import unittest
from pathlib import Path

from tests.test_daw_keys import TRACKS, run_js

ROOT = Path(__file__).resolve().parent.parent
SHAPE = ROOT / "tests" / "data" / "engine_tools_shape.json"


class EngineToolsShapeHasHealthTools(unittest.TestCase):
    def test_plugin_health_tools_present_in_shape(self):
        data = json.loads(SHAPE.read_text(encoding="utf-8"))
        names = {t["name"] for t in data["tools"]}
        for tool in ("plugin_scan_status", "plugin_blocklist", "plugin_rescan"):
            self.assertIn(tool, names, f"{tool} missing from engine_tools_shape.json")

    def test_the_assistant_is_never_offered_them(self):
        from hypnomix.app import daw_assist as DA
        names = [t["name"] for t in json.loads(SHAPE.read_text(encoding="utf-8"))["tools"]]
        self.assertTrue(DA.PLUGIN_HEALTH_TOOLS <= DA.NEVER_OFFERED)
        self.assertFalse(DA.PLUGIN_HEALTH_TOOLS & set(DA.offered(names, view="mixer", enabled=DA.GROUPS)))


class PluginCrashMessageFlow(unittest.TestCase):
    def test_once_per_plugin_retry_and_stopped_message(self):
        r = run_js(
            self,
            TRACKS
            + r"""
HX.mcp = { connected: false, tools: [], has: function (n) { return !this.tools.length || this.tools.includes(n); } };
var dialogs = [];
HX.dialog = function (opts) {
  dialogs.push(opts);
  /* choose 'retry' for failed & blocklisted, 'keep' for bypassed */
  return Promise.resolve(opts.buttons.length > 1 ? 'retry' : 'keep');
};

var out = {};
HX.pluginHealth.check().then(function (first) {
  out.firstCount = first.length;
  out.dialogCount1 = dialogs.length;
  out.firstTitle = dialogs[0] ? dialogs[0].title : '';
  out.firstBody = dialogs[0] ? dialogs[0].body : '';
  out.firstButtons = dialogs[0] ? dialogs[0].buttons.map(function (b) { return b.label; }) : [];
  out.bypassedButtons = dialogs[1] ? dialogs[1].buttons.map(function (b) { return b.label; }) : [];
  out.rescanCallsAfterRetry = HX.MOCK_PLUGIN_HEALTH.rescanCalls;
  out.blocklistAfterRetry = HX.MOCK_PLUGIN_HEALTH.blocklist.length;
  out.stoppedNamed = HX.pluginHealth.formatStoppedMessage({});
  return HX.pluginHealth.check();
}).then(function (second) {
  out.secondCount = second.length;
  out.dialogCount2 = dialogs.length;

  /* hide when connected to an engine missing plugin_scan_status and plugin_blocklist */
  HX.mcp.connected = true;
  HX.mcp.tools = ['tracks_list', 'transport_play'];
  out.availableWhenMissing = HX.pluginHealth.available();
  return HX.pluginHealth.check();
}).then(function (whenMissing) {
  out.countWhenMissing = whenMissing.length;
  print(JSON.stringify(out));
});
""",
            ["store.js", "mock.js", "plugin_health.js"],
        )
        self.assertEqual(r["firstCount"], 3)
        self.assertEqual(r["dialogCount1"], 3)
        self.assertIn("BrokenDemo.vst3", r["firstTitle"])
        self.assertIn("Your session is safe.", r["firstBody"])
        self.assertEqual(r["firstButtons"], ["Keep it off", "Try again"])
        self.assertEqual(r["bypassedButtons"], ["Keep it off"])
        self.assertEqual(r["rescanCallsAfterRetry"], 1)
        self.assertEqual(r["blocklistAfterRetry"], 0)
        self.assertIn("au:bad-crash", r["stoppedNamed"])
        self.assertEqual(r["secondCount"], 0)
        self.assertEqual(r["dialogCount2"], r["dialogCount1"])
        self.assertFalse(r["availableWhenMissing"])
        self.assertEqual(r["countWhenMissing"], 0)


if __name__ == "__main__":
    unittest.main()
