"""Tests for calm plug-in crash / hang / scan-failure / watchdog-bypass notices
(r24-app-plugin-crash-message): engine_tools_shape.json entries, mock tools,
once-per-plugin calm dialog with Keep it off / Try again (blocklist remove,
format-scoped rescan, clear_bypassed), exit code 75 hung plug-in handling,
scanning suppression, kind:id remembered keys, and runtime hiding."""
import io
import json
import unittest
from pathlib import Path

from tests.test_daw_keys import FAKE_DOM, JS, TRACKS, run_js
from tests import _jscheck
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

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
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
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


class DawExit75HungPlugin(unittest.TestCase):
    """Exit code 75 (audio thread hung by a plug-in) sets hung_plugin in Engine.status() and restarts."""

    def test_exit_75_sets_hung_plugin_flag_and_restarts(self):
        from hypnomix.app.daw import Engine

        eng = Engine(binary="/nonexistent/engine")
        eng._gen = 1
        eng.state = "running"
        eng.mode = "engine"
        restarted = []
        eng.start = lambda **kw: restarted.append(kw)

        class FakeProc:
            pid = 42424
            stdout = io.StringIO("")
            def wait(self): return 75
            def poll(self): return 75

        eng._read(FakeProc(), 1)
        st = eng.status()
        self.assertEqual(st["state"], "crashed")
        self.assertTrue(st["hung_plugin"])
        self.assertIn("75", st["error"])
        self.assertEqual(len(restarted), 1)
        self.assertEqual(restarted[0]["_restart_gen"], 1)

    def test_a_start_the_person_asked_for_clears_the_flag(self):
        from hypnomix.app.daw import Engine

        eng = Engine(binary="/nonexistent/engine")
        eng.hung_plugin = True
        try:
            eng.start(wait=False)
        except Exception:
            pass
        self.assertFalse(eng.status()["hung_plugin"])


class PluginCrashMessageFlow(unittest.TestCase):
    def test_once_per_plugin_retry_clear_bypassed_and_stopped_message(self):
        r = run_js(
            self,
            TRACKS
            + r"""
HX.mcp = { connected: true, tools: ['plugin_scan_status', 'plugin_blocklist', 'plugin_rescan'],
  has: function (n) { return this.tools.includes(n); },
  call: function (n, a) { return HX.mockPluginHealthTools.call(n, a); } };
var dialogs = [], toasts = [];
HX.toast = function (t) { toasts.push(t); };
HX.dialog = function (opts) {
  dialogs.push(opts);
  /* choose 'retry' for blocklisted, 'keep' for bypassed */
  return Promise.resolve(opts.buttons.length > 1 ? 'retry' : 'keep');
};

var out = {};
HX.pluginHealth.check().then(function (first) {
  out.firstCount = first.length;
  out.dialogCount1 = dialogs.length;
  out.toasts1 = toasts.slice();
  out.bypassedTitle = dialogs[0] ? dialogs[0].title : '';
  out.bypassedBody = dialogs[0] ? dialogs[0].body : '';
  out.bypassedButtons = dialogs[0] ? dialogs[0].buttons.map(function (b) { return b.label; }) : [];
  out.blocklistedButtons = dialogs[1] ? dialogs[1].buttons.map(function (b) { return b.label; }) : [];
  out.blocklistAfterRetry = HX.MOCK_PLUGIN_HEALTH.blocklist.length;
  out.bypassedAfterKeep = HX.MOCK_PLUGIN_HEALTH.bypassed.length;
  out.stoppedMessage = HX.pluginHealth.formatStoppedMessage({});
  /* explicit retry of a failed scan item rescans only its format */
  var failedItem = first.find(function (x) { return x.kind === 'failed'; });
  return HX.pluginHealth.tryAgain(failedItem);
}).then(function () {
  out.rescanCallsAfterRetry = HX.MOCK_PLUGIN_HEALTH.rescanCalls;
  out.lastRescanArgs = HX.MOCK_PLUGIN_HEALTH.lastRescanArgs;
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
        self.assertEqual(r["dialogCount1"], 2)  # bypassed + blocklisted open dialogs; scan-failed is summarized in one calm toast
        self.assertTrue(any("BrokenDemo.vst3" in t and "Your session is safe." in t for t in r["toasts1"]), r["toasts1"])
        self.assertIn("Heavy Reverb", r["bypassedTitle"])
        self.assertIn("Your session is safe.", r["bypassedBody"])
        # plain words: the engine's "watchdog" / "stalled" reason only repeats the sentence in jargon
        self.assertNotIn("watchdog", r["bypassedBody"].lower())
        self.assertNotIn("stalled", r["bypassedBody"].lower())
        # Try again on a blocklisted plug-in toasts in plain words, not 'Removed … from the blocklist'
        self.assertTrue(any("can load again" in t for t in r["toasts1"]), r["toasts1"])
        self.assertFalse(any("blocklist" in t.lower() for t in r["toasts1"]), r["toasts1"])
        self.assertEqual(r["bypassedButtons"], ["Keep it off"])
        self.assertEqual(r["blocklistedButtons"], ["Keep it off", "Try again"])
        self.assertEqual(r["rescanCallsAfterRetry"], 1)
        self.assertEqual(r["lastRescanArgs"], {"force": True, "formats": ["vst3"]})
        self.assertEqual(r["blocklistAfterRetry"], 0)
        self.assertEqual(r["bypassedAfterKeep"], 0)
        self.assertNotIn("au:bad-crash", r["stoppedMessage"])
        self.assertIn("stopped unexpectedly", r["stoppedMessage"])
        self.assertEqual(r["secondCount"], 0)
        self.assertEqual(r["dialogCount2"], r["dialogCount1"])
        self.assertFalse(r["availableWhenMissing"])
        self.assertEqual(r["countWhenMissing"], 0)


class FriendlyNamesAndReasons(unittest.TestCase):
    def test_au_ids_get_a_name_and_reasons_hide_paths_and_info_lines(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var PH = HX.pluginHealth, out = {};
out.auName = PH.friendlyName({ id: 'aufx-ampr-FuMo' });
out.instName = PH.friendlyName({ id: 'aumu-rDB2-iZtp' });
out.cache = PH.describeIssue({ id: 'aufx-rDB2-iZtp', kind: 'failed',
  reason: 'Cannot parse AUv2 cache file /Users/someone/Library/Caches/Hypnomix9/auv2-arm64/db818924abcdef.a2i' });
out.info = PH.describeIssue({ id: 'aufx-ampr-FuMo', kind: 'failed', reason: '[Info]: Scanning AU: 1635083896-1634562162' });
out.plain = PH.describeIssue({ name: 'Broken.vst3', kind: 'failed', reason: 'crashed during scan' });
print(JSON.stringify(out));
""",
            ["store.js", "mock.js", "plugin_health.js"],
        )
        self.assertEqual(r["auName"], "AU effect \u2018ampr\u2019 (FuMo)")
        self.assertEqual(r["instName"], "AU instrument \u2018rDB2\u2019 (iZtp)")
        self.assertIn("(Cannot parse AUv2 cache file)", r["cache"])
        self.assertNotIn("/Users/", r["cache"])
        self.assertNotIn("Info", r["info"])
        self.assertNotIn("(", r["info"].replace("(FuMo)", ""))
        self.assertIn("(crashed during scan) Your session is safe.", r["plain"])


class NoDemoNoticesOffline(unittest.TestCase):
    def test_no_notice_without_an_engine(self):
        # the built-in demo list (a fake crashed plug-in) must never pop up when no engine is connected
        r = run_js(
            self,
            TRACKS
            + r"""
HX.mcp = { connected: false, tools: [], has: function () { return false; } };
var dialogs = [];
HX.dialog = function (opts) { dialogs.push(opts); return Promise.resolve('keep'); };
HX.pluginHealth.check().then(function (items) {
  print(JSON.stringify({ count: items.length, dialogs: dialogs.length }));
});
""",
            ["store.js", "mock.js", "plugin_health.js"],
        )
        self.assertEqual(r, {"count": 0, "dialogs": 0})


class HungPluginAndScanningAndKindKey(unittest.TestCase):
    """Exit-75 hung plug-in notice says it hung (not crashed) even if previously kept off;
    scan failures are skipped while scanning is true; remembered choices are keyed by kind:id."""

    def test_hung_plugin_message_scanning_skip_and_kind_key(self):
        r = run_js(
            self,
            TRACKS
            + r"""
HX.mcp = { connected: true, tools: ['plugin_scan_status', 'plugin_blocklist', 'plugin_rescan'],
  has: function (n) { return this.tools.includes(n); },
  call: function (n, a) { return HX.mockPluginHealthTools.call(n, a); } };

HX.MOCK_PLUGIN_HEALTH.scanning = true;
HX.MOCK_PLUGIN_HEALTH.failed = [
  { format: 'vst3', path: '/Library/Audio/Plug-Ins/VST3/StillScanning.vst3', status: 'error', reason: 'Busy' }
];
HX.MOCK_PLUGIN_HEALTH.bypassed = [
  { id: 'au:same-id', name: 'SamePlug', elapsedMs: 60, reason: 'Watchdog timeout' }
];
HX.MOCK_PLUGIN_HEALTH.blocklist = [
  { id: 'au:hung-synth', reason: 'Hung audio thread past watchdog limit' }
];

/* pretend au:hung-synth was kept off earlier */
HX.pluginHealth.seen.add('blocklisted:au:hung-synth');

var dialogs = [];
HX.dialog = function (opts) {
  dialogs.push({ title: opts.title, body: opts.body });
  return Promise.resolve('keep');
};

var out = {};
/* trigger engine-app with hung_plugin: true -> should announce au:hung-synth as hung, skip StillScanning while scanning=true */
HX.pluginHealth.check({ hungPlugin: true }).then(function () {
  out.firstDialogs = dialogs.slice();
  /* now au:same-id was kept off as bypassed; if it later appears as blocklisted, it must still be announced */
  HX.MOCK_PLUGIN_HEALTH.blocklist.push({ id: 'au:same-id', reason: 'Crashed engine during previous load' });
  dialogs.length = 0;
  return HX.pluginHealth.check();
}).then(function () {
  out.secondDialogs = dialogs.slice();
  print(JSON.stringify(out));
});
""",
            ["store.js", "mock.js", "plugin_health.js"],
        )
        titles1 = [d["title"] for d in r["firstDialogs"]]
        self.assertNotIn("Plug-in turned off: StillScanning.vst3", titles1)
        hung = [d for d in r["firstDialogs"] if "au:hung-synth" in d["title"]]
        self.assertEqual(len(hung), 1, r["firstDialogs"])
        self.assertIn("froze the audio, so it was switched off", hung[0]["body"])
        self.assertNotIn("audio thread", hung[0]["body"])                  # the engine's reason only repeated it in jargon
        self.assertNotIn("after a crash", hung[0]["body"])
        self.assertEqual([d["title"] for d in r["secondDialogs"]], ["Plug-in turned off: au:same-id"])
        self.assertIn("switched off after a crash", r["secondDialogs"][0]["body"])


class OneDialogAtATimeAndHonestRetry(unittest.TestCase):
    """The view says 'live' twice as it connects (the poll, then the meter stream): one dialog per plug-in, not two.
    Try again on a blocklisted plug-in sends {action: 'remove', id}; a refused call never says 'Removed'. Keep it off is
    remembered in localStorage by kind:id and survives a reload of the page."""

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
  answers[0]('keep');                       // the bypassed one: Keep it off
  return ticks(40);
}).then(function () {
  answers[1]('retry');                      // the blocklisted one: Try again, which the engine refuses here
  return ticks(40);
}).then(function () {
  out.remove = calls.filter(function (c) { return c[0] === 'plugin_blocklist' && c[1].action === 'remove'; }).map(function (c) { return c[1]; });
  out.clearBypassed = calls.filter(function (c) { return c[0] === 'plugin_blocklist' && c[1].action === 'clear_bypassed'; }).map(function (c) { return c[1]; });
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
        self.assertEqual(r["openAtOnce"], ["Plug-in turned off: Heavy Reverb"])      # one dialog, not one per 'live'
        self.assertEqual(len(r["dialogs"]), 2, r["dialogs"])
        self.assertEqual(r["remove"], [{"action": "remove", "id": "au:bad-crash"}])
        self.assertEqual(r["clearBypassed"], [{"action": "clear_bypassed", "id": "vst3:watchdog-1"}])
        self.assertFalse([t for t in r["toasts"] if t.startswith("Removed")], r["toasts"])
        self.assertTrue([t for t in r["toasts"] if t.startswith("Could not try")], r["toasts"])
        self.assertTrue([t for t in r["toasts"] if "BrokenDemo.vst3" in t], r["toasts"])
        self.assertIn("failed:/Library/Audio/Plug-Ins/VST3/BrokenDemo.vst3", r["stored"])
        self.assertIn("bypassed:vst3:watchdog-1", r["stored"])
        self.assertNotIn("blocklisted:au:bad-crash", r["stored"])                      # Try again forgets it
        self.assertEqual(r["afterReload"], ["Plug-in turned off: au:bad-crash"])     # failed again: announced again



class HangNoticeOncePerHangAndKnownFormats(unittest.TestCase):
    """The app's hung_plugin flag stays up until the person starts the engine: a reload of the page must not announce the
    same hang again (hung_at is remembered), a new hang (another hung_at) is announced. A scan failure in a format
    plugin_rescan does not take (ladspa, lua) rescans every format instead of sending an argument the engine refuses."""

    def test_daw_status_carries_hung_at_only_while_the_flag_is_up(self):
        from hypnomix.app.daw import Engine
        eng = Engine(binary="/nonexistent/engine")
        self.assertEqual(eng.status()["hung_at"], 0)
        eng.hung_plugin, eng.hung_at = True, 123.5
        self.assertEqual(eng.status()["hung_at"], 123.5)

    def test_reload_does_not_ask_again_for_the_same_hang(self):
        r = run_js_after(
            self,
            r"""
var store = {};
var localStorage = { getItem: function (k) { return k in store ? store[k] : null; }, setItem: function (k, v) { store[k] = String(v); }, removeItem: function (k) { delete store[k]; } };
""",
            ["store.js", "mock.js", "plugin_health.js"],
            TRACKS
            + r"""
HX.mcp = { connected: true, tools: ['plugin_blocklist'],
  has: function (n) { return this.tools.includes(n); }, call: function (n, a) { return HX.mockPluginHealthTools.call(n, a); } };
HX.MOCK_PLUGIN_HEALTH.blocklist = [{ id: 'lv2:hang', reason: 'Hung audio thread past watchdog limit' }];
var dialogs = [];
HX.dialog = function (o) { dialogs.push(o.title); return Promise.resolve('keep'); };
function ticks(n) { var p = Promise.resolve(); for (var i = 0; i < n; i++) p = p.then(function () {}); return p; }
var out = {};
HX.emit('engine-app', { hung_plugin: true, hung_at: 100.5 });
ticks(40).then(function () {
  out.first = dialogs.slice();
  eval(PH_SOURCE);                      /* a reload: the flag is still up, same hang */
  dialogs.length = 0;
  HX.emit('engine-app', { hung_plugin: true, hung_at: 100.5 });
  return ticks(40);
}).then(function () {
  out.afterReload = dialogs.slice();
  eval(PH_SOURCE);                      /* another reload, and this time a new hang of the same plug-in */
  HX.emit('engine-app', { hung_plugin: true, hung_at: 200.25 });
  return ticks(40);
}).then(function () {
  out.newHang = dialogs.slice();
  print(JSON.stringify(out));
});
""",
        )
        self.assertEqual(r["first"], ["Plug-in turned off: lv2:hang"])
        self.assertEqual(r["afterReload"], [])
        self.assertEqual(r["newHang"], ["Plug-in turned off: lv2:hang"])

    def test_try_again_on_an_unknown_format_rescans_all(self):
        r = run_js(
            self,
            TRACKS
            + r"""
HX.mcp = { connected: true, tools: ['plugin_scan_status', 'plugin_rescan'],
  has: function (n) { return this.tools.includes(n); }, call: function (n, a) { return HX.mockPluginHealthTools.call(n, a); } };
HX.pluginHealth.tryAgain({ id: '/usr/lib/ladspa/odd.so', name: 'odd.so', kind: 'failed', format: 'ladspa' }).then(function () {
  print(JSON.stringify(HX.MOCK_PLUGIN_HEALTH.lastRescanArgs));
});
""",
            ["store.js", "mock.js", "plugin_health.js"],
        )
        self.assertEqual(r, {"force": True})


class DummyBackendSkipsAutoAuScan(unittest.TestCase):
    """Explicit Dummy backend (-b 'None (Dummy)') must skip background AU/VST3/LV2 plugin scans just like self.dummy."""

    def test_dummy_backend_skips_ensure_macos_au_scanned(self):
        import sys
        from unittest import mock
        from hypnomix.app.daw import Engine

        eng = Engine(binary="/nonexistent/engine")
        eng.state = "running"
        eng.mode = "engine"
        eng.port = 49999
        eng.dummy = False
        eng.backend = "None (Dummy)"

        called = []
        eng._read_tool = lambda u, t, a: called.append(t) or {}
        with mock.patch.object(sys, "platform", "darwin"):
            ran = eng._ensure_macos_au_scanned()
        self.assertFalse(ran)
        self.assertEqual(called, [])


if __name__ == "__main__":
    unittest.main()
