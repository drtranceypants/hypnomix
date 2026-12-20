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
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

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
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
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
var foundMenu = (HX.SHORTCUTS || []).filter(function (s) { return s.binds && s.binds.indexOf('Mod+Alt+N') >= 0; });
var foundAudio = (HX.SHORTCUTS || []).filter(function (s) { return s.binds && s.binds.indexOf('Mod+T') >= 0; });
var foundMidi = (HX.SHORTCUTS || []).filter(function (s) { return s.binds && s.binds.indexOf('Mod+Shift+T') >= 0; });
var seen = {}, dupes = [];
(HX.SHORTCUTS || []).forEach(function (s) {
  if (['Transport', 'Editing', 'Views', 'Browser', 'Assistant'].indexOf(s.group) < 0) return;
  (s.binds || []).forEach(function (b) {
    if (b.indexOf('Mod+') === 0 || b.indexOf('Alt+') === 0) {
      if (seen[b]) dupes.push([b, seen[b], s.label]);
      else seen[b] = s.label;
    }
  });
});
print(JSON.stringify({ foundMenu: foundMenu, foundAudio: foundAudio, foundMidi: foundMidi, dupes: dupes }));
""", scripts=("shortcuts.js",))
        self.assertEqual(len(out["foundMenu"]), 1, "Mod+Alt+N must be listed in HX.SHORTCUTS")
        self.assertEqual(len(out["foundAudio"]), 1, "Mod+T (Insert audio track) must be listed in HX.SHORTCUTS")
        self.assertEqual(len(out["foundMidi"]), 1, "Mod+Shift+T (Insert MIDI track) must be listed in HX.SHORTCUTS")
        self.assertEqual(out["dupes"], [], f"Colliding modifier shortcuts in HX.SHORTCUTS: {out['dupes']}")

    def test_add_track_shortcut_opens_menu_and_adds_track(self):
        app_js = (JS / "app.js").read_text(encoding="utf-8")
        self.assertIn("mod && e.altKey && e.code === 'KeyN'", app_js)
        self.assertIn("act('addAudioTrack')", app_js)
        self.assertIn("act('addMidiTrack')", app_js)
        out = run_add_track_js(self, SETUP_ARRANGE + r"""
HX.mcp = { connected: false, has: function () { return false; } };
HX.mountArrange();
HX.openAddTrackMenu();
var menu = document.body.all(function (k) { return k.cls.indexOf('add-track-pop') >= 0; })[0];
if (menu) menu.querySelectorAll('button')[0].click();
HX.addTrack('audio');
HX.addTrack('midi');
print(JSON.stringify({ hasMenu: !!menu, tracksAfter: HX.S.session.tracks.length, lastKind: HX.S.session.tracks[HX.S.session.tracks.length - 1].kind }));
""")
        self.assertTrue(out["hasMenu"])
        self.assertEqual(out["tracksAfter"], 3)
        self.assertEqual(out["lastKind"], "midi")


# the page's own script order: regions.js shares HX.opHandlers and takes every op that is not storeOwned
PAGE_SCRIPTS = ("util.js", "timemap.js", "store.js", "tempogrid.js", "regions.js", "trackview.js", "arrange.js", "shortcuts.js")
PICK = r"""
var toasts = []; HX.toast = function (m) { toasts.push(m); };
function pick(i) {
  HX.$('#addTrackBtn').click();
  var menu = document.body.all(function (k) { return k.cls.indexOf('add-track-pop') >= 0; })[0];
  menu.querySelectorAll('button')[i].click();
}
"""


class AddTrackWithPageScripts(unittest.TestCase):
    def test_demo_add_and_undo_with_regions_loaded(self):
        out = run_add_track_js(self, SETUP_ARRANGE + PICK + r"""
HX.mcp = { connected: false, has: function () { return false; } };
HX.mountArrange();
pick(0);
HX.serial(function () {
  var after = HX.S.session.tracks.length, hist = HX.S.history.length;
  HX.undo().then(function () {
    print(JSON.stringify({ after: after, hist: hist, undone: HX.S.session.tracks.length, toasts: toasts }));
  });
});
""", scripts=PAGE_SCRIPTS)
        self.assertEqual(out["after"], 1, out)
        self.assertEqual(out["hist"], 1, out)
        self.assertEqual(out["undone"], 0, out)
        self.assertFalse([m for m in out["toasts"] if "refused" in m.lower()], out["toasts"])

    def test_live_add_keeps_history_and_zoom_and_undo_keeps_a_track_with_clips(self):
        out = run_add_track_js(self, SETUP_ARRANGE + PICK + r"""
var calls = [], engine = [];
HX.mcp = {
  connected: true,
  has: function () { return true; },
  call: function (tool, args) {
    calls.push(tool);
    if (tool === 'tracks_add') { var id = 'r' + (engine.length + 1); engine.push(id); return Promise.resolve({ created: { routes: [{ id: id }] } }); }
    return Promise.resolve({});
  }
};
HX.liveEngine = { touch: function () {}, afterChange: function () {}, send: function () { return undefined; } };
/* the real one starts the history afresh and fits the zoom */
HX.loadFromEngine = function () {
  HX.S.session.tracks = engine.map(function (id) { return { id: id, name: 'Audio ' + id, real: true, height: 60, clips: [], devices: [], sends: [], faderDb: 0, pan: 0 }; });
  HX.S.history = []; HX.S.future = []; HX.S.ui.zoom = 3;
  HX.emit('session');
  return Promise.resolve(HX.S.session);
};
HX.mountArrange();
HX.S.ui.zoom = 24;
HX.S.history.push({ label: 'an earlier edit', ops: [] });
pick(0);
HX.serial(function () {
  var out = { hist: HX.S.history.map(function (h) { return h.label; }), zoom: HX.S.ui.zoom, sel: HX.S.ui.trackId, tracks: HX.S.session.tracks.length };
  HX.track('r1').clips.push({ id: 'c1', start: 0, len: 4 });
  HX.undo().then(function () {
    out.calls = calls; out.histAfterUndo = HX.S.history.length; out.toasts = toasts;
    print(JSON.stringify(out));
  });
});
""", scripts=PAGE_SCRIPTS)
        self.assertEqual(out["hist"], ["an earlier edit", "Add audio track"], out)
        self.assertEqual(out["zoom"], 24, out)
        self.assertEqual(out["sel"], "r1", out)
        self.assertEqual(out["tracks"], 1, out)
        self.assertNotIn("track_remove", out["calls"], out)
        self.assertEqual(out["histAfterUndo"], 2, out)
        self.assertTrue(any("kept" in m for m in out["toasts"]), out["toasts"])


if __name__ == "__main__":
    unittest.main()
