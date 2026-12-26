"""Tests for the Sync Bar (Ableton Link & MIDI Clock UI):
- Mock sync tools in mock.js (Demo mode)
- Transport bar Link toggle with peer count (Link / Link (N)) and Start/Stop Sync toggle (default off)
- MIDI Clock & Sync popover: Send MIDI Clock + output port picker (midi_clock_send),
  Sync Source (Internal, MIDI Clock, Ableton Link) + input port picker (transport_set_sync_source)
- Clean hiding when connected to an engine without link_get_state / transport_set_sync_source
- Markup and documentation presence"""
import unittest
from pathlib import Path

from tests.test_daw_keys import TRACKS, run_js

ROOT = Path(__file__).resolve().parent.parent


class MockSyncTools(unittest.TestCase):
    def test_mock_sync_tools_demo_mode(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var out = {};
HX.mockSyncTools.call('link_get_state', {}).then(function (s0) {
  out.s0 = s0;
  return HX.mockSyncTools.call('link_set_enabled', { enabled: true });
}).then(function (s1) {
  out.s1 = s1;
  return HX.mockSyncTools.call('link_set_start_stop_sync', { enabled: true });
}).then(function (s2) {
  out.s2 = s2;
  return HX.mockSyncTools.call('link_set_tempo', { bpm: 128 });
}).then(function (s3) {
  out.s3 = s3;
  return HX.mockSyncTools.call('midi_clock_send', { enabled: true, port: 'midi:out:1' });
}).then(function (c1) {
  out.c1 = c1;
  return HX.mockSyncTools.call('transport_set_sync_source', { source: 'midi_clock', port: 'midi:in:2' });
}).then(function (src1) {
  out.src1 = src1;
  return HX.mockSyncTools.call('midi_list_ports', {});
}).then(function (ports) {
  out.ports = ports;
  print(JSON.stringify(out));
});
""",
            ["store.js", "mock.js"],
        )
        self.assertFalse(r["s0"]["enabled"])
        self.assertFalse(r["s0"]["startStopSync"])
        self.assertEqual(r["s0"]["peers"], 0)
        self.assertTrue(r["s1"]["enabled"])
        self.assertEqual(r["s1"]["peers"], 2)
        self.assertTrue(r["s2"]["startStopSync"])
        self.assertEqual(r["s3"]["tempo"], 128)
        self.assertTrue(r["c1"]["enabled"])
        self.assertEqual(r["c1"]["port"], "midi:out:1")
        self.assertEqual(r["src1"]["source"], "midi_clock")
        self.assertEqual(r["src1"]["port"], "midi:in:2")
        self.assertGreaterEqual(len(r["ports"]["inputs"]), 2)
        self.assertGreaterEqual(len(r["ports"]["outputs"]), 2)


class LinkIsRemembered(unittest.TestCase):
    def test_a_new_engine_gets_the_saved_link_switches_and_the_button_saves_them(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var saved = { link_enabled: true, link_start_stop: true }, calls = [];
HX.settings = {
  get: function (s, k, f) { return k in saved ? saved[k] : f; },
  set: function (s, k, v) { saved[k] = v; return Promise.resolve({}); },
};
HX.mcp = {
  connected: true, tools: ['link_get_state', 'link_set_enabled', 'link_set_start_stop_sync'], has: function () { return true; },
  call: function (name, a) { if (name !== 'link_get_state') calls.push(name + ' ' + a.enabled); return Promise.resolve({}); },
};
var out = {};
HX.sync.applySavedLink().then(function () { return HX.sync.applySavedLink(); }).then(function () {
  out.calls = calls.splice(0); out.on = HX.sync.state.linkEnabled;
  return HX.sync.setLinkEnabled(false);
}).then(function () {
  out.saved = saved.link_enabled;
  print(JSON.stringify(out));
  HX.sync.setLinkEnabled(false);
});
""",
            ["util.js", "store.js", "mock.js", "sync.js"],
        )
        self.assertEqual(r["calls"], ["link_set_start_stop_sync true", "link_set_enabled true"])
        self.assertTrue(r["on"])
        self.assertFalse(r["saved"])


class SyncBarUI(unittest.TestCase):
    def test_transport_controls_and_popover_in_demo_mode(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var btnLink = document.createElement('button'); btnLink.id = 'btnLink'; btnLink.hidden = true;
var btnSS = document.createElement('button'); btnSS.id = 'btnLinkStartStop'; btnSS.hidden = true;
var btnSync = document.createElement('button'); btnSync.id = 'btnSyncOpts'; btnSync.hidden = true;
document.body.append(btnLink, btnSS, btnSync);
HX.$ = function (s) {
  if (s === '#btnLink') return btnLink;
  if (s === '#btnLinkStartStop') return btnSS;
  if (s === '#btnSyncOpts') return btnSync;
  return null;
};
HX.mcp = { connected: false, tools: [], has: function () { return true; } };
HX.sync.mountTransport();
var out = {
  initLinkHidden: btnLink.hidden,
  initLinkText: btnLink.textContent,
  initSSPressed: btnSS.getAttribute('aria-pressed'),
  initSyncHidden: btnSync.hidden,
};
HX.sync.setLinkEnabled(true).then(function () {
  out.afterEnableText = btnLink.textContent;
  out.afterEnablePressed = btnLink.getAttribute('aria-pressed');
  return HX.sync.setStartStopSync(true);
}).then(function () {
  out.afterSSPressed = btnSS.getAttribute('aria-pressed');
  return HX.sync.setLinkTempo(124.5);
}).then(function () {
  out.linkTempo = HX.sync.state.linkTempo;
  return HX.sync.openPopover();
}).then(function (pop) {
  out.popExists = !!pop;
  function findById(node, id) {
    if (!node) return null;
    if (node.id === id || (node.getAttribute && node.getAttribute('id') === id)) return node;
    var ch = node.kids || node.children || node.childNodes || [];
    for (var i = 0; i < ch.length; i++) {
      var found = findById(ch[i], id);
      if (found) return found;
    }
    return null;
  }
  var sendChk = findById(pop, 'syncSendClock');
  var outSel = findById(pop, 'syncOutPort');
  var srcSel = findById(pop, 'syncSourceSel');
  var inSel = findById(pop, 'syncInPort');
  out.hasSendChk = !!sendChk;
  out.hasOutSel = !!outSel;
  out.hasSrcSel = !!srcSel;
  out.hasInSel = !!inSel;
  out.inDisabledInitially = inSel ? inSel.disabled : null;
  return HX.sync.setMidiClockSend(true, 'midi:out:1').then(function () {
    return HX.sync.setSyncSource('midi_clock', 'midi:in:1');
  });
}).then(function () {
  out.midiClockSend = HX.sync.state.midiClockSend;
  out.midiClockOutputPort = HX.sync.state.midiClockOutputPort;
  out.syncSource = HX.sync.state.syncSource;
  out.syncInputPort = HX.sync.state.syncInputPort;
  HX.sync.closePopover();
  print(JSON.stringify(out));
});
""",
            ["util.js", "store.js", "mock.js", "sync.js"],
        )
        self.assertFalse(r["initLinkHidden"])
        self.assertEqual(r["initLinkText"], "Link")
        self.assertEqual(r["initSSPressed"], "false")
        self.assertFalse(r["initSyncHidden"])
        self.assertEqual(r["afterEnableText"], "Link (2)")
        self.assertEqual(r["afterEnablePressed"], "true")
        self.assertEqual(r["afterSSPressed"], "true")
        self.assertEqual(r["linkTempo"], 124.5)
        self.assertTrue(r["popExists"])
        self.assertTrue(r["hasSendChk"])
        self.assertTrue(r["hasOutSel"])
        self.assertTrue(r["hasSrcSel"])
        self.assertTrue(r["hasInSel"])
        self.assertTrue(r["inDisabledInitially"])
        self.assertTrue(r["midiClockSend"])
        self.assertEqual(r["midiClockOutputPort"], "midi:out:1")
        self.assertEqual(r["syncSource"], "midi_clock")
        self.assertEqual(r["syncInputPort"], "midi:in:1")

    def test_hidden_when_engine_lacks_sync_tools_and_shown_when_present(self):
        r = run_js(
            self,
            TRACKS
            + r"""
var btnLink = document.createElement('button'); btnLink.id = 'btnLink'; btnLink.hidden = true;
var btnSS = document.createElement('button'); btnSS.id = 'btnLinkStartStop'; btnSS.hidden = true;
var btnSync = document.createElement('button'); btnSync.id = 'btnSyncOpts'; btnSync.hidden = true;
document.body.append(btnLink, btnSS, btnSync);
HX.$ = function (s) {
  if (s === '#btnLink') return btnLink;
  if (s === '#btnLinkStartStop') return btnSS;
  if (s === '#btnSyncOpts') return btnSync;
  return null;
};
var calls = [];
HX.mcp = {
  connected: true,
  tools: ['transport_play', 'transport_stop'],
  has: function (n) { return this.tools.includes(n); },
  call: function (name, args) {
    calls.push({ name: name, args: args });
    if (name === 'link_get_state') return Promise.resolve({ enabled: true, peers: 3, startStopSync: false, tempo: 120 });
    if (name === 'link_set_enabled') return Promise.resolve({ enabled: !!args.enabled, peers: args.enabled ? 3 : 0, startStopSync: false });
    if (name === 'link_set_start_stop_sync') return Promise.resolve({ enabled: true, peers: 3, startStopSync: !!args.enabled });
    if (name === 'link_set_tempo') return Promise.resolve({ enabled: true, peers: 3, tempo: args.bpm });
    if (name === 'midi_clock_send') return Promise.resolve({ ok: true, enabled: !!args.enabled, port: args.port || '' });
    if (name === 'transport_set_sync_source') return Promise.resolve({ ok: true, source: args.source, port: args.port || '' });
    return Promise.resolve({});
  },
};
HX.sync.mountTransport();
var out = {
  noToolsLinkHidden: btnLink.hidden,
  noToolsSSHidden: btnSS.hidden,
  noToolsSyncHidden: btnSync.hidden,
};
HX.mcp.tools = [
  'link_get_state',
  'link_set_enabled',
  'link_set_start_stop_sync',
  'link_set_tempo',
  'midi_clock_send',
  'transport_set_sync_source',
];
HX.sync.syncUI();
out.withToolsLinkHidden = btnLink.hidden;
out.withToolsSSHidden = btnSS.hidden;
out.withToolsSyncHidden = btnSync.hidden;
HX.sync.setLinkEnabled(true).then(function () {
  out.liveLinkText = btnLink.textContent;
  return HX.sync.setStartStopSync(true);
}).then(function () {
  return HX.sync.setLinkTempo(130);
}).then(function () {
  return HX.sync.setMidiClockSend(true, 'out-1');
}).then(function () {
  return HX.sync.setSyncSource('link');
}).then(function () {
  out.calls = calls;
  print(JSON.stringify(out));
});
""",
            ["util.js", "store.js", "mock.js", "sync.js"],
        )
        self.assertTrue(r["noToolsLinkHidden"])
        self.assertTrue(r["noToolsSSHidden"])
        self.assertTrue(r["noToolsSyncHidden"])
        self.assertFalse(r["withToolsLinkHidden"])
        self.assertFalse(r["withToolsSSHidden"])
        self.assertFalse(r["withToolsSyncHidden"])
        self.assertEqual(r["liveLinkText"], "Link (3)")
        names = [c["name"] for c in r["calls"]]
        self.assertEqual(
            names,
            [
                "link_set_enabled",
                "link_set_start_stop_sync",
                "link_set_tempo",
                "midi_clock_send",
                "transport_set_sync_source",
            ],
        )


class SyncMarkupAndDocs(unittest.TestCase):
    def test_index_html_has_sync_controls_and_script(self):
        html = (ROOT / "hypnomix/app/daw/index.html").read_text(encoding="utf-8")
        for needle in ('id="btnLink"', 'id="btnLinkStartStop"', 'id="btnSyncOpts"', 'src="js/sync.js"'):
            self.assertIn(needle, html)

    def test_wiki_and_app_md_document_sync_bar(self):
        wiki = (ROOT / "hypnomix/app/wiki/articles/18-daw.html").read_text(encoding="utf-8")
        app_md = (ROOT / "docs/APP.md").read_text(encoding="utf-8")
        self.assertIn("Sync Bar", wiki)
        self.assertIn("Ableton Link", wiki)
        self.assertIn("MIDI Clock", wiki)
        self.assertIn("link_get_state", app_md)
        self.assertIn("transport_set_sync_source", app_md)
        self.assertIn("midi_clock_send", app_md)


if __name__ == "__main__":
    unittest.main()
