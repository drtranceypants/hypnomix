"""Tests for adding a track from the Studio page (M8) and the empty-session hint (c11).

Runs the page scripts (store.js, trackview.js, arrange.js, shortcuts.js, app.js) in
JavaScriptCore or Node.js against the stand-in DOM from test_daw_click_everything.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_daw_click_everything import HARNESS

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "hypnomix" / "app" / "daw" / "js"


def run_add_track_js(case, body, scripts=("timemap.js", "store.js", "tempogrid.js", "trackview.js", "arrange.js", "shortcuts.js")):
    cmd = _jscheck.need_runner(case)
    src = HARNESS + "\n"
    for name in scripts:
        src += (JS / name).read_text(encoding="utf-8") + "\n"
    src += body
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=60, encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


SETUP_ARRANGE = r"""
var viewArrange = new El('div'); viewArrange.id = 'viewArrange'; document.body.append(viewArrange);
var els = { '#viewArrange': viewArrange };
var orig$ = HX.$;
HX.$ = function (s) {
  if (els[s]) return els[s];
  if (s && s[0] === '#') {
    var id = s.slice(1);
    return document.body.all(function (k) { return k.id === id; })[0] || null;
  }
  return orig$ ? orig$(s) : null;
};
HX.S.session = { name: 'Empty', tempo: 120, sampleRate: 48000, lengthBeats: 64, loop: { on: false, start: 0, end: 16 }, tracks: [], returns: [], master: { id: 'm', name: 'Master', isMaster: true, height: 64, color: '#888', clips: [], devices: [], sends: [], faderDb: 0, pan: 0 } };
HX.S.ui.view = 'arrange';
HX.S.ui.zoom = 24;
HX.S.ui.scrollX = 0;
"""


class AddTrackAndEmptyHint(unittest.TestCase):
    def test_m8_add_track_menu_and_live_engine_calls(self):
        out = run_add_track_js(self, SETUP_ARRANGE + r"""
var mcpCalls = [];
var refreshes = 0;
HX.mcp = {
  connected: true,
  has: function () { return true; },
  call: function (tool, args) {
    mcpCalls.push({ tool: tool, args: args });
    return Promise.resolve({ created: { routes: [{ id: 'r-' + mcpCalls.length, name: tool }] } });
  }
};
HX.liveEngine = {
  touch: function () {},
  afterChange: function () {},
  send: function () { return undefined; },
  refresh: function () { refreshes++; return Promise.resolve(); }
};
HX.mountArrange();
var btn = HX.$('#addTrackBtn');
var out = { hasBtn: !!btn, items: [], calls: [], historyLen: 0, refreshes: 0, blockedCalls: 0 };
if (btn) {
  btn.click();
  var menu = document.body.all(function (k) { return k.cls.indexOf('add-track-pop') >= 0; })[0];
  out.hasMenu = !!menu;
  if (menu) {
    var opts = menu.querySelectorAll('button');
    out.items = opts.map(function (b) { return b.textContent || b.kids.map(function (c) { return c.text || (c.kids && c.kids[0] && c.kids[0].text) || ''; }).join(''); });
    opts[0].click(); // Audio
    btn.click();
    menu = document.body.all(function (k) { return k.cls.indexOf('add-track-pop') >= 0; })[0];
    menu.querySelectorAll('button')[1].click(); // MIDI
    btn.click();
    menu = document.body.all(function (k) { return k.cls.indexOf('add-track-pop') >= 0; })[0];
    menu.querySelectorAll('button')[2].click(); // Bus
  }
  // Edit lock respected
  HX.exportBusy = function () { return true; };
  btn.click();
  menu = document.body.all(function (k) { return k.cls.indexOf('add-track-pop') >= 0; })[0];
  if (menu) menu.querySelectorAll('button')[0].click();
}
HX.serial(function () {
  out.calls = mcpCalls;
  out.historyLen = HX.S.history.length;
  out.refreshes = refreshes;
  print(JSON.stringify(out));
});
""")
        self.assertTrue(out["hasBtn"], "Arrangement tool row must have #addTrackBtn")
        self.assertTrue(out.get("hasMenu"), "Clicking #addTrackBtn must open the add-track menu")
        self.assertEqual([i.strip() for i in out["items"]], ["Audio", "MIDI", "Bus"])
        self.assertEqual(len(out["calls"]), 3, out["calls"])
        self.assertEqual(out["calls"][0]["tool"], "tracks_add")
        self.assertEqual(out["calls"][0]["args"]["type"], "audio")
        self.assertEqual(out["calls"][1]["tool"], "tracks_add")
        self.assertEqual(out["calls"][1]["args"]["type"], "midi")
        self.assertEqual(out["calls"][2]["tool"], "buses_add")
        self.assertEqual(out["historyLen"], 3)
        self.assertEqual(out["refreshes"], 3)

    def test_m8_demo_mode_adds_mock_track_and_c11_empty_hint_disappears(self):
        out = run_add_track_js(self, SETUP_ARRANGE + r"""
HX.mcp = { connected: false, has: function () { return false; } };
HX.mountArrange();
var hint = viewArrange.querySelector('.arr-empty');
var out = {
  hasHint: !!hint,
  hintVisibleEmpty: hint ? !hint.hidden : false,
  hintText: hint ? hint.kids.map(function (k) { return k.text || ''; }).join('') : '',
  tracksBefore: HX.S.session.tracks.length
};
var btn = HX.$('#addTrackBtn');
if (btn) {
  btn.click();
  var menu = document.body.all(function (k) { return k.cls.indexOf('add-track-pop') >= 0; })[0];
  if (menu) menu.querySelectorAll('button')[0].click();
}
out.tracksAfter = HX.S.session.tracks.length;
out.hintVisibleAfter = hint ? !hint.hidden : true;
print(JSON.stringify(out));
""")
        self.assertTrue(out["hasHint"], "Empty Arrangement must render .arr-empty")
        self.assertTrue(out["hintVisibleEmpty"], ".arr-empty must be visible when there are no tracks")
        self.assertIn("No tracks yet: Add track, or drop audio files here", out["hintText"])
        self.assertEqual(out["tracksBefore"], 0)
        self.assertEqual(out["tracksAfter"], 1)
        self.assertFalse(out["hintVisibleAfter"], ".arr-empty must hide as soon as a track exists")

    def test_m8_shortcut_in_shortcuts_overlay(self):
        out = run_add_track_js(self, r"""
var found = (HX.SHORTCUTS || []).filter(function (s) { return s.binds && s.binds.indexOf('Mod+Shift+T') >= 0; });
print(JSON.stringify({ found: found }));
""", scripts=("shortcuts.js",))
        self.assertEqual(len(out["found"]), 1, "Mod+Shift+T must be listed in HX.SHORTCUTS")


if __name__ == "__main__":
    unittest.main()
