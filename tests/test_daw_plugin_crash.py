"""Tests for calm plug-in crash / scan-failure / watchdog-bypass notices
(r24-app-plugin-crash-message): engine_tools_shape.json entries, mock tools,
once-per-plugin calm dialog with Keep it off / Try again (blocklist remove + rescan),
runtime hiding when tools are absent, and engine-stopped message naming last plug-in."""
import json
import unittest
from pathlib import Path

from tests.test_daw_keys import FAKE_DOM, JS, TRACKS, run_js
from tests import _jscheck

ROOT = Path(__file__).resolve().parent.parent
SHAPE = ROOT / "tests" / "data" / "engine_tools_shape.json"


def run_js_after(case, prelude, files, body):
    """run_js with `prelude` before the files (a localStorage stand-in); PH_SOURCE in `body` loads plugin_health.js again,
    as a reload of the page does."""
    import subprocess, tempfile
    cmd = _jscheck.need_runner(case)
    ph = (JS / "plugin_health.js").read_text(encoding="utf-8")
    src = (FAKE_DOM + prelude + "".join((JS / f).read_text(encoding="utf-8") + "\n" for f in files)
           + "var PH_SOURCE = " + json.dumps(ph) + ";\n" + body)
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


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


class OneDialogAtATimeAndHonestRetry(unittest.TestCase):
    """The view says 'live' twice as it connects (the poll, then the meter stream): one dialog per plug-in, not two.
    Try again on a blocklisted plug-in sends {action: 'remove', id}; a refused call never says 'Removed'. Keep it off is
    remembered in localStorage and survives a reload of the page."""

    def test_two_live_events_one_dialog_retry_shape_and_kept_off_after_reload(self):
        r = run_js_after(
            self,
            r"""
var store = {};
var localStorage = { getItem: function (k) { return k in store ? store[k] : null; }, setItem: function (k, v) { store[k] = String(v); }, removeItem: function (k) { delete store[k]; } };
""",
            ["store.js", "mock.js", "plugin_health.js"],
            TRACKS
            + r"""
HX.mcp = { connected: true, tools: ['plugin_scan_status', 'plugin_blocklist', 'plugin_rescan'],
  has: function (n) { return this.tools.includes(n); }, call: function (n, a) { return HX.mockPluginHealthTools.call(n, a); } };
var calls = [], toasts = [], dialogs = [], answers = [];
var orig = HX.mockPluginHealthTools.call;
HX.mockPluginHealthTools.call = function (n, a) {
  calls.push([n, a]);
  if (n === 'plugin_blocklist' && a.action === 'remove') return Promise.reject(new Error('Missing id for plugin_blocklist remove'));
  return orig(n, a);
};
HX.toast = function (t) { toasts.push(t); };
HX.dialog = function (o) { dialogs.push(o.title); return new Promise(function (res) { answers.push(res); }); };
function ticks(n) { var p = Promise.resolve(); for (var i = 0; i < n; i++) p = p.then(function () {}); return p; }
var out = {};
HX.emit('live'); HX.emit('live');
ticks(40).then(function () {
  out.openAtOnce = dialogs.slice();
  answers[0]('keep');                       // the scan failure: Keep it off
  return ticks(40);
}).then(function () {
  answers[1]('keep');                       // the bypassed one
  return ticks(40);
}).then(function () {
  answers[2]('retry');                      // the blocklisted one: Try again, which the engine refuses here
  return ticks(40);
}).then(function () {
  out.remove = calls.filter(function (c) { return c[0] === 'plugin_blocklist' && c[1].action === 'remove'; }).map(function (c) { return c[1]; });
  out.toasts = toasts.slice();
  out.dialogs = dialogs.slice();
  out.stored = JSON.parse(store['hx_plugin_health_kept_off_v1'] || '[]');
  /* a reload: the page's script runs again with the same localStorage; only the one still blocklisted asks again */
  eval(PH_SOURCE);
  dialogs.length = 0;
  HX.dialog = function (o) { dialogs.push(o.title); return Promise.resolve('keep'); };
  return HX.pluginHealth.check();
}).then(function () {
  out.afterReload = dialogs.slice();
  print(JSON.stringify(out));
});
""",
        )
        self.assertEqual(r["openAtOnce"], ["Plug-in turned off: BrokenDemo.vst3"])      # one dialog, not one per 'live'
        self.assertEqual(len(r["dialogs"]), 3, r["dialogs"])
        self.assertEqual(r["remove"], [{"action": "remove", "id": "au:bad-crash"}])
        self.assertFalse([t for t in r["toasts"] if t.startswith("Removed")], r["toasts"])
        self.assertTrue([t for t in r["toasts"] if t.startswith("Could not try")], r["toasts"])
        self.assertIn("/Library/Audio/Plug-Ins/VST3/BrokenDemo.vst3", r["stored"])
        self.assertIn("vst3:watchdog-1", r["stored"])
        self.assertNotIn("au:bad-crash", r["stored"])                                 # Try again forgets it
        self.assertEqual(r["afterReload"], ["Plug-in turned off: au:bad-crash"])     # failed again: announced again


if __name__ == "__main__":
    unittest.main()
