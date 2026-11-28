"""Tests for the Studio Browser Plug-ins section (r24-app-plugin-browser-insert):
mock tool shapes, engine_tools_shape.json entries, grouping by format & category,
search, Rescan progress, double-click & drag insert, greyed failed/blocklisted plug-ins,
and hiding the feature when plugin_list_available is missing from tools/list."""
import json
import unittest
from pathlib import Path

from tests.test_daw_keys import TRACKS, run_js

ROOT = Path(__file__).resolve().parent.parent
SHAPE = ROOT / "tests" / "data" / "engine_tools_shape.json"


class EngineToolsShapeHasPluginTools(unittest.TestCase):
    def test_new_plugin_tools_present_in_shape(self):
        data = json.loads(SHAPE.read_text(encoding="utf-8"))
        names = {t["name"] for t in data["tools"]}
        for tool in (
            "plugin_list_available",
            "plugin_rescan",
            "plugin_scan_status",
            "plugin_blocklist",
        ):
            self.assertIn(tool, names, f"{tool} missing from engine_tools_shape.json")


class MockPluginTools(unittest.TestCase):
    def test_mock_tools_and_untouched_browser_lists(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var out = {};
out.sounds = HX.BROWSER.items.sounds.length;
out.drums = HX.BROWSER.items.drums.length;
out.clips = HX.BROWSER.items.clips.length;
out.samples = HX.BROWSER.items.samples.length;
Promise.all([
  HX.mockPluginTools.call('plugin_list_available', {}),
  HX.mockPluginTools.call('plugin_scan_status', {}),
  HX.mockPluginTools.call('plugin_blocklist', {}),
  HX.mockPluginTools.call('plugin_add', { id: 'a', pluginId: 'au:eq-1' }),
]).then(function (res) {
  out.availCount = res[0].plugins.length;
  out.status = res[1];
  out.blocklistCount = res[2].entries.length;
  out.added = res[3];
  out.trackDevices = HX.track('a').devices.map(function (d) { return d.name; });
  return HX.mockPluginTools.call('plugin_add', { id: 'a', pluginId: 'au:bad-1' }).then(
    function () { out.badAllowed = true; },
    function (e) { out.badError = e.message; }
  );
}).then(function () {
  print(JSON.stringify(out));
});
""",
            ["store.js", "mock.js"],
        )
        self.assertGreater(r["sounds"], 0)
        self.assertGreater(r["drums"], 0)
        self.assertGreater(r["clips"], 0)
        self.assertGreater(r["samples"], 0)
        self.assertGreaterEqual(r["availCount"], 5)
        self.assertFalse(r["status"]["scanning"])
        self.assertGreaterEqual(r["blocklistCount"], 2)
        self.assertTrue(r["added"]["ok"])
        self.assertIn("Channel EQ", r["trackDevices"])
        self.assertNotIn("badAllowed", r)
        self.assertIn("Crashed", r["badError"])


class BrowserPluginsSection(unittest.TestCase):
    def test_grouping_search_rescan_insert_and_hide_when_missing(self):
        r = run_js(
            self,
            TRACKS
            + r"""
document.createElementNS = function (ns, tag) { return document.createElement(tag); };
(function () { var P = Object.getPrototypeOf(document.createElement('div')); if (!P.appendChild) P.appendChild = function (k) { this.append(k); return k; }; })();   /* browser.js builds its icons with appendChild */
var browserEl = document.createElement('div');
browserEl.id = 'browser';
document.body.append(browserEl);
HX.$ = function (s) { return s === '#browser' ? browserEl : null; };
HX.$$ = function (s, root) { return (root || browserEl).querySelectorAll(s); };
HX.fitCanvas = function () { return { clearRect: function () {}, fillRect: function () {} }; };
HX.css = function () { return '#aaa'; };
HX.S.session.snapshots = [];
HX.mcp = { connected: false, tools: [], has: function (n) { return !this.tools.length || this.tools.includes(n); } };

HX.mountBrowser();
var out = {};
HX.refreshBrowserPlugins().then(function () {
  var plugCat = browserEl.all(function (el) { return el.attrs['data-cat'] === 'plug'; })[0];
  out.hasPlugCat = !!plugCat;
  plugCat.click();

  out.formats = browserEl.all(function (el) { return 'data-format' in el.attrs; }).map(function (el) { return el.attrs['data-format']; });
  out.catsCount = browserEl.all(function (el) { return 'data-category' in el.attrs; }).length;
  var bad = browserEl.all(function (el) { return el.cls.indexOf('plugin-bad') >= 0; });
  out.badCount = bad.length;
  out.badReason = bad[0] ? bad[0].attrs.title : '';

  HX.select('a');
  var okRow = browserEl.all(function (el) { return el.attrs['data-plugin-id'] === 'au:eq-1'; })[0];
  out.draggable = okRow ? okRow.attrs.draggable : null;
  okRow.fire('dblclick', {});

  var badRow = browserEl.all(function (el) { return el.attrs['data-plugin-id'] === 'au:bad-1'; })[0];
  out.badDraggable = badRow ? badRow.attrs.draggable : null;
  badRow.fire('dblclick', {});

  return HX.insertPlugin(HX.track('b'), { pluginId: 'vst3:del-1', uniqueId: 'vst3-del-1', name: 'BBD Delay', type: 'VST3', status: 'ok' });
}).then(function () {
  /* search filters plug-ins */
  HX.browserSearch.value = 'plate';
  HX.browserSearch.fire('input', { target: HX.browserSearch });
  out.searchMatches = browserEl.all(function (el) { return 'data-plugin-id' in el.attrs; }).length;

  /* hide feature when connected and plugin_list_available is missing */
  HX.mcp.connected = true;
  HX.mcp.tools = ['tracks_list', 'transport_play'];
  return HX.refreshBrowserPlugins();
}).then(function () {
  out.hiddenWhenMissing = !browserEl.all(function (el) { return el.attrs['data-cat'] === 'plug'; }).length;
  out.trackADevices = HX.track('a').devices.map(function (d) { return d.name; });
  out.trackBDevices = HX.track('b').devices.map(function (d) { return d.name; });
  print(JSON.stringify(out));
});
""",
            ["store.js", "mock.js", "browser.js"],
        )
        self.assertTrue(r["hasPlugCat"])
        self.assertIn("AU", r["formats"])
        self.assertIn("VST3", r["formats"])
        self.assertIn("LV2", r["formats"])
        self.assertGreaterEqual(r["catsCount"], 3)
        self.assertGreaterEqual(r["badCount"], 2)
        self.assertTrue(r["badReason"])
        self.assertEqual(r["draggable"], "true")
        self.assertEqual(r["badDraggable"], "false")
        self.assertIn("Channel EQ", r["trackADevices"])
        self.assertNotIn("Broken Tape", r["trackADevices"])
        self.assertIn("BBD Delay", r["trackBDevices"])
        self.assertEqual(r["searchMatches"], 1)
        self.assertTrue(r["hiddenWhenMissing"])


class RealEngineShapes(unittest.TestCase):
    """The engine's own replies: pluginId is "type:uniqueId", the blocklist is keyed by uniqueId,
    scan failures by path (plugin_scan_status.failed)."""

    def test_blocklist_and_scan_failures_grey_the_listed_plugin(self):
        r = run_js(
            self,
            TRACKS
            + r"""
document.createElementNS = function (ns, tag) { return document.createElement(tag); };
(function () { var P = Object.getPrototypeOf(document.createElement('div')); if (!P.appendChild) P.appendChild = function (k) { this.append(k); return k; }; })();   /* browser.js builds its icons with appendChild */
var browserEl = document.createElement('div');
browserEl.id = 'browser';
document.body.append(browserEl);
HX.$ = function (s) { return s === '#browser' ? browserEl : null; };
HX.$$ = function (s, root) { return (root || browserEl).querySelectorAll(s); };
HX.fitCanvas = function () { return { clearRect: function () {}, fillRect: function () {} }; };
HX.css = function () { return '#aaa'; };
HX.S.session.snapshots = [];
var REPLY = {
  plugin_list_available: { count: 2, plugins: [
    { pluginId: 'vst3:AAA', type: 'vst3', typeLabel: 'VST3', name: 'Good Comp', category: 'Dynamics', creator: 'X', uniqueId: 'AAA', path: '/p/Good.vst3', status: 'normal', hidden: false },
    { pluginId: 'vst3:BBB', type: 'vst3', typeLabel: 'VST3', name: 'Hung Verb', category: 'Reverb', creator: 'X', uniqueId: 'BBB', path: '/p/Hung.vst3', status: 'normal', hidden: false } ] },
  plugin_blocklist: { ok: true, action: 'list', count: 1, entries: [{ id: 'BBB', reason: 'Hung audio thread past watchdog limit' }] },
  plugin_scan_status: { scanning: false, ok: true, currentPlugin: '', counts: { vst3: 2, au: 0, vst: 0, lv2: 0 }, failedCount: 1,
    failed: [{ format: 'vst3', path: '/p/Broken.vst3', status: 'timeout', reason: 'Scan timed out' }], bypassed: [] },
};
HX.mcp = { connected: true, tools: Object.keys(REPLY), has: function (n) { return this.tools.includes(n); },
  call: function (n) { return Promise.resolve(REPLY[n]); } };
HX.mountBrowser();
HX.refreshBrowserPlugins().then(function () {
  browserEl.all(function (el) { return el.attrs['data-cat'] === 'plug'; })[0].click();
  var rows = browserEl.all(function (el) { return 'data-plugin-id' in el.attrs; });
  print(JSON.stringify(rows.map(function (el) { return [el.attrs['data-plugin-id'], el.attrs['data-status'], el.attrs.title]; })));
});
""",
            ["store.js", "mock.js", "browser.js"],
        )
        rows = {pid: (st, title) for pid, st, title in r}
        self.assertEqual(set(rows), {"vst3:AAA", "vst3:BBB", "/p/Broken.vst3"})   # no extra row named after the bare uniqueId
        self.assertEqual(rows["vst3:AAA"][0], "normal")
        self.assertEqual(rows["vst3:BBB"], ("blocklisted", "Hung audio thread past watchdog limit"))
        self.assertEqual(rows["/p/Broken.vst3"], ("failed", "Scan timed out"))


class ConnectedInsertIsOneUndoStep(unittest.TestCase):
    def test_connected_insert_goes_through_live_add_plugin(self):
        r = run_js(
            self,
            TRACKS
            + r"""
document.createElementNS = function (ns, tag) { return document.createElement(tag); };
(function () { var P = Object.getPrototypeOf(document.createElement('div')); if (!P.appendChild) P.appendChild = function (k) { this.append(k); return k; }; })();   /* browser.js builds its icons with appendChild */
var calls = [];
HX.mcp = { connected: true, tools: ['plugin_list_available', 'plugin_add'], has: function (n) { return this.tools.includes(n); } };
HX.liveEngine = { addPlugin: function (t, p, opts) { calls.push({ t: t.id, p: p.pluginId, viaAdd: !!(opts && opts.viaAdd) }); return Promise.resolve(); } };
HX.insertPlugin(HX.track('a'), { pluginId: 'x:1', uniqueId: 'u1', name: 'Good', type: 'LV2', status: 'ok' })
.then(function () { return HX.insertPlugin(HX.track('a'), { pluginId: 'x:2', name: 'Bad', status: 'blocklisted', reason: 'nope' }); })
.then(function () { HX.mcp.tools = ['plugin_list_available']; return HX.insertPlugin(HX.track('a'), { pluginId: 'x:3', name: 'Old', status: 'ok' }); })
.then(function () { print(JSON.stringify({ calls: calls })); });
""",
            ["store.js", "mock.js", "browser.js"],
        )
        self.assertEqual(r["calls"], [{"t": "a", "p": "x:1", "viaAdd": True}, {"t": "a", "p": "x:3", "viaAdd": False}])

    def test_live_add_plugin_via_add_is_one_call_and_records_history(self):
        lv = (ROOT / "hypnomix" / "app" / "daw" / "js" / "live.js").read_text(encoding="utf-8")
        add = lv[lv.index("L.addPlugin = async function"):lv.index("L.removePlugin = async function")]
        via = add[add.index("if (opts && opts.viaAdd)"):add.index("} else {")]
        self.assertEqual(via.count("HX.mcp.call("), 1)
        self.assertIn("'plugin_add'", via)
        self.assertIn("param: 'plugChain'", add)
        self.assertLess(add.index("HX.editBlocked()"), add.index("'plugin_add'"))
        shape = {t["name"]: t for t in json.loads(SHAPE.read_text(encoding="utf-8"))["tools"]}
        self.assertNotIn("plugin_add", shape)             # the engine adds through plugin_add_by_plugin_id / _by_unique_id
        self.assertEqual(set(shape["plugin_blocklist"]["properties"]), {"action", "id"})


if __name__ == "__main__":
    unittest.main()
