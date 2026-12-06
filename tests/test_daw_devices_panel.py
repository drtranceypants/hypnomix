"""HypnoMix Studio's Clip view and device rack (r16 fix-devices-panel): the Clip view follows its clip (waveform after a
split, start, length and fades after an edit, the real source file), a plug-in's own Enable control is not listed beside
the header's Active button, the rack scrolls and keeps names readable, and a plug-in add or remove is one step in the
edit queue so a quick undo waits for it.

The queue and the control list RUN on stand-in pages (test_daw_keys, test_daw_plugins); the drawn parts are held to the
source and the CSS, and were not looked at in a browser."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_daw_keys import TRACKS, run_js
from tests.test_daw_plugins import HARNESS

APP = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw"


def read(rel):
    return (APP / rel).read_text(encoding="utf-8")


class EditQueue(unittest.TestCase):
    def test_an_undo_pressed_during_a_plugin_add_waits_for_the_add(self):
        r = run_js(self, TRACKS + r"""
HX.toast = function () {}; HX.mcp.connected = false;
var order = [], release;
var adding = HX.serial(function () { order.push('add starts'); return new Promise(function (ok) { release = ok; }).then(function () { HX.S.history.push({ label: 'Add', ops: [] }); order.push('add done'); }); });
HX.undo();                                           /* pressed at once: nothing to undo yet unless it waits */
Promise.resolve().then(function () {}).then(function () {}).then(function () { order.push('undo queued'); release(); return adding; }).then(function () { return new Promise(function (ok) { var n = 0; (function w() { if (HX.S.future.length || ++n > 40) ok(); else Promise.resolve().then(w); })(); }); }).then(function () {
  print(JSON.stringify({ order: order, hist: HX.S.history.length, fut: HX.S.future.length })); });
""", ["store.js"])
        self.assertEqual(r["order"], ["add starts", "undo queued", "add done"])
        self.assertEqual((r["hist"], r["fut"]), (0, 1))                      # the undo found the add's entry

    def test_both_plugin_calls_run_inside_it(self):
        live = read("js/live.js")
        self.assertIn("L.addPlugin = (t, p, opts) => (HX.serial ? HX.serial(() => addBody(t, p, opts)) : addBody(t, p, opts));", live)
        self.assertIn("L.removePlugin = (t, d) => (HX.serial ? HX.serial(() => removeBody(t, d)) : removeBody(t, d));", live)
        self.assertIn("HX.serial = serial;", read("js/store.js"))


class OwnEnable(unittest.TestCase):
    def test_a_plugins_own_enable_switch_is_not_listed_but_other_controls_are(self):
        run = _jscheck.need_runner(self)
        src = HARNESS + read("js/devices.js") + r"""
function p(n, min, max) { return { n: n, v: 0, min: min, max: max }; }
var d = { real: true, loaded: true, uid: 'x', params: [p('Enable', 0, 1), p('Enabled', 0, 1), p('Enable Boost', 0, 1), p('Enable', 0, 5), p('Level', 0, 1)] };
print(JSON.stringify(HX.devGroups(d).map(function (g) { return g.items.map(function (x) { return x.p.n + '#' + x.pi; }); })));
"""
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            f = Path(tmp) / "check.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(run + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), [["Enable Boost#2", "Enable#3", "Level#4"]])   # the index of each stays the engine's

    def test_the_header_says_active_and_bypass_in_its_tooltip(self):
        dev = read("js/devices.js")
        self.assertIn("d.on ? 'Active' : 'Bypassed'", dev)
        self.assertIn("'Active · ' + (d.on ? 'click to bypass '", dev)


class ClipView(unittest.TestCase):
    def test_it_redraws_when_peaks_arrive_and_after_region_edits(self):
        dev = read("js/devices.js")
        self.assertIn("HX.on('peaks', (id) => { if (S.ui.bottom === 'clip' && id === S.ui.clipId) render(); });", dev)
        self.assertIn("HX.on('regions', () => { if (S.ui.bottom === 'clip' && !HX.dragging) render(); });", dev)
        self.assertIn("regionMove|regionTrim|regionFades|regionMute", dev)
        self.assertIn(".test(op.param) && op.key === S.ui.clipId", dev)
        self.assertIn("HX.on('select', render);", dev)                          # a new selection draws the whole body again

    def test_source_is_the_files_name(self):
        dev, rg = read("js/devices.js"), read("js/regions.js")
        self.assertIn("c.source || 'HypnoMix Studio region'", dev)
        self.assertIn("source: baseName(g.sourceName)", rg)
        self.assertIn("info.sourceName", rg)

    def test_the_source_name_drops_its_folder(self):
        run = _jscheck.need_runner(self)
        rg = read("js/regions.js")
        a = rg.index("  const baseName"); b = rg.index("\n", a)
        src = rg[a:b] + "\nconsole.log(JSON.stringify([baseName('/s/audio/Drums_Loop.wav'), baseName('C:\\\\a\\\\Lead.wav'), baseName('Bass.wav'), baseName(undefined)]));"
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as tmp:
            f = Path(tmp) / "check.js"
            f.write_text(src, encoding="utf-8")
            r = subprocess.run(run + [str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), ["Drums_Loop.wav", "Lead.wav", "Bass.wav", ""])


class RackLayout(unittest.TestCase):
    def test_the_rack_scrolls_names_wrap_and_the_device_name_stays_in_view(self):
        css = read("css/live.css")
        self.assertIn(".dev-chain { overflow-y: auto; }", css)
        self.assertIn(".dev { min-height: min-content; }", css)
        self.assertIn(".dev-t b { position: static;", css)
        self.assertRegex(read("css/app.css"), r"\.dev-t b \{[^}]*overflow: hidden; text-overflow: ellipsis; flex: 1 1 auto;")
        self.assertIn("-webkit-line-clamp: 2", css)
        self.assertIn("h('span.label', { title: p.n }, name)", read("js/devices.js"))


class PresetAnchorAndSidechain(unittest.TestCase):
    def test_mix05_preset_menu_re_resolves_live_anchor_after_save_rename_delete(self):
        r = run_js(
            self,
            r"""
var innerWidth = 1280, innerHeight = 800;
var requestAnimationFrame = function () {};
var _origSetAttr = El.prototype.setAttribute;
El.prototype.setAttribute = function (k, v) {
  _origSetAttr.call(this, k, v);
  if (k === 'value') this.value = String(v);
};
var _origH = HX.h;
HX.h = function (sel, attrs) {
  var el = _origH.apply(HX, arguments);
  if (attrs && attrs.style) Object.assign(el.style, attrs.style);
  return el;
};
El.prototype.remove = function () {
  if (this.parent) {
    var arr = this.parent.kids || [];
    var idx = arr.indexOf(this);
    if (idx >= 0) arr.splice(idx, 1);
  }
  this.parent = null;
};
function checkSubtree(root, target) {
  if (!root || !target) return false;
  if (root === target) return true;
  var kids = root.kids || [];
  for (var i = 0; i < kids.length; i++) {
    if (checkSubtree(kids[i], target)) return true;
  }
  return false;
}
Object.defineProperty(El.prototype, 'isConnected', {
  get: function () { return checkSubtree(document.body, this); },
  configurable: true,
});
El.prototype.getBoundingClientRect = function () {
  if (!this.isConnected) return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 };
  if (this.cls && this.cls.indexOf('dev-pre') >= 0) {
    return { left: 420, top: 680, right: 484, bottom: 700, width: 64, height: 20 };
  }
  return { left: 100, top: 650, right: 300, bottom: 780, width: 200, height: 130 };
};
var devEl = document.createElement('div'); devEl.id = 'devices';
var devSub = document.createElement('span'); devSub.id = 'devSub';
document.body.append(devEl);
HX.$ = function (s) { return s === '#devices' ? devEl : s === '#devSub' ? devSub : null; };
HX.$$ = function (s, root) { return (root || devEl).querySelectorAll(s); };
HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
HX.fitCanvas = function () { return { clearRect: function () {}, beginPath: function () {}, moveTo: function () {}, lineTo: function () {}, stroke: function () {}, fill: function () {}, closePath: function () {}, fillText: function () {}, setLineDash: function () {} }; };
HX.css = function () { return '#aaa'; };
HX.prefs = { get: function (k, d) { return d; }, set: function () {} };
HX.liveEngine = {};
HX.mcp = { connected: false, tools: [], has: function () { return false; } };
HX.api = { inApp: false };
"""
            + "\n"
            + (Path(APP / "js" / "store.js").read_text(encoding="utf-8"))
            + "\n"
            + (Path(APP / "js" / "mock.js").read_text(encoding="utf-8"))
            + "\n"
            + (Path(APP / "js" / "devices.js").read_text(encoding="utf-8"))
            + "\n"
            + TRACKS
            + r"""
HX.S.ui = { bottom: 'devices', trackId: 'a' };
HX.track('a').devices.push({
  id: 'd1', name: 'ACE EQ', kind: 'eq', on: true,
  params: [{ n: 'Low', v: 2, min: -12, max: 12, unit: 'dB', def: 0 }],
});
HX.select('a');
HX.mountDevices();

var preBtn0 = devEl.all(function (el) { return el.cls.indexOf('dev-pre') >= 0; })[0];
preBtn0.fire('click', {});
var pickOpen = document.body.all(function (el) { return el.cls.indexOf('hx-preset-pick') >= 0; })[0];
var origPreEl = preBtn0;

// Save a preset via menu UI -> calls saveUserPreset -> render() detaches preBtn0!
var saveInp = pickOpen.all(function (el) { return el.cls.indexOf('pre-save-inp') >= 0; })[0];
var saveGo = pickOpen.all(function (el) { return el.cls.indexOf('pre-save-go') >= 0; })[0];
saveInp.value = 'Warm Vocal';
saveGo.fire('click', {});

Promise.resolve().then(function () {}).then(function () {}).then(function () {
  var detachedRect = origPreEl.getBoundingClientRect();
  var pickAfterSave = document.body.all(function (el) { return el.cls.indexOf('hx-preset-pick') >= 0; })[0];
  var preBtn1 = devEl.all(function (el) { return el.cls.indexOf('dev-pre') >= 0; })[0];
  var styleAfterSave = Object.assign({}, pickAfterSave.style);

  // Rename preset -> calls renameUserPreset -> render() detaches preBtn1!
  var renBtn = pickAfterSave.all(function (el) { return el.cls.indexOf('pre-act-btn') >= 0 && el.cls.indexOf('danger') < 0; })[0];
  renBtn.fire('click', {});
  var rInp = pickAfterSave.all(function (el) { return el.cls.indexOf('pre-save-inp') >= 0 && el.value === 'Warm Vocal'; })[0];
  var rGo = pickAfterSave.all(function (el) { return el.cls.indexOf('pre-save-go') >= 0 && el.kids.some(function (k) { return k.text === 'OK'; }); })[0];
  rInp.value = 'Bright Vocal';
  rGo.fire('click', {});

  return Promise.resolve().then(function () {}).then(function () {}).then(function () {
    var pickAfterRename = document.body.all(function (el) { return el.cls.indexOf('hx-preset-pick') >= 0; })[0];
    var styleAfterRename = Object.assign({}, pickAfterRename.style);

    // Delete preset -> calls deleteUserPreset -> render() detaches preBtn2!
    var delBtn = pickAfterRename.all(function (el) { return el.cls.indexOf('pre-act-btn') >= 0 && el.cls.indexOf('danger') >= 0; })[0];
    delBtn.fire('click', {});

    return Promise.resolve().then(function () {}).then(function () {}).then(function () {
      var pickAfterDelete = document.body.all(function (el) { return el.cls.indexOf('hx-preset-pick') >= 0; })[0];
      var styleAfterDelete = Object.assign({}, pickAfterDelete.style);
      print(JSON.stringify({
        origDetached: !origPreEl.isConnected,
        detachedLeft: detachedRect.left,
        sameButtonObject: origPreEl === preBtn1,
        saveLeft: styleAfterSave.left,
        saveBottom: styleAfterSave.bottom,
        saveTop: styleAfterSave.top || null,
        renameLeft: styleAfterRename.left,
        renameBottom: styleAfterRename.bottom,
        renameTop: styleAfterRename.top || null,
        deleteLeft: styleAfterDelete.left,
        deleteBottom: styleAfterDelete.bottom,
        deleteTop: styleAfterDelete.top || null,
      }));
    });
  });
});
""",
            [],
        )
        self.assertTrue(r["origDetached"])
        self.assertEqual(r["detachedLeft"], 0)
        self.assertFalse(r["sameButtonObject"])
        for action in ("save", "rename", "delete"):
            self.assertEqual(r[action + "Left"], "420px", action)
            self.assertIsNotNone(r[action + "Bottom"], action)
            self.assertIsNone(r[action + "Top"], action)

    def test_mix06_sidechain_filters_pure_midi_commits_undo_and_rolls_back_on_error(self):
        # Part 1: with store.js (HX.opHandlers + HX.commit/undo)
        r = run_js(
            self,
            r"""
var requestAnimationFrame = function () {};
var devEl = document.createElement('div'); devEl.id = 'devices';
var devSub = document.createElement('span'); devSub.id = 'devSub';
document.body.append(devEl);
HX.$ = function (s) { return s === '#devices' ? devEl : s === '#devSub' ? devSub : null; };
HX.$$ = function (s, root) { return (root || devEl).querySelectorAll(s); };
HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
HX.fitCanvas = function () { return { clearRect: function () {}, beginPath: function () {}, moveTo: function () {}, lineTo: function () {}, stroke: function () {}, fill: function () {}, closePath: function () {}, fillText: function () {}, setLineDash: function () {} }; };
HX.css = function () { return '#aaa'; };
HX.prefs = { get: function (k, d) { return d; }, set: function () {} };
var scCalls = [];
var rejectNext = false;
HX.mcp = {
  connected: true,
  tools: ['plugin_set_sidechain', 'plugin_get_sidechain'],
  has: function (n) { return this.tools.indexOf(n) >= 0; },
  call: function (name, args) {
    scCalls.push({ name: name, args: args, rejected: rejectNext });
    if (name === 'plugin_get_sidechain') {
      return Promise.resolve({ sidechains: [{ canSidechain: true, switch: { on: false, label: 'Sidechain' }, sources: [] }] });
    }
    if (name === 'plugin_set_sidechain' && rejectNext) {
      return Promise.reject(new Error('The source has no audio to send'));
    }
    return Promise.resolve({ ok: true, sidechain: { canSidechain: true, switch: { on: args.source_track_id !== 'none', label: 'Sidechain' }, sources: args.source_track_id !== 'none' ? [{ trackId: args.source_track_id }] : [] } });
  },
};
HX.liveEngine = { touch: function () {}, afterChange: function () {}, ref: function () { return null; }, send: function () {} };
"""
            + "\n"
            + (Path(APP / "js" / "store.js").read_text(encoding="utf-8"))
            + "\n"
            + (Path(APP / "js" / "devices.js").read_text(encoding="utf-8"))
            + r"""
var vox = { id: 't1', name: 'Vox', kind: 'audio', real: true, clips: [], sends: [], devices: [
  { id: 'c1', name: 'ACE Compressor', kind: 'comp', on: true, real: true, index: 0, loaded: true, params: [{ n: 'Sidechain', v: 0, min: 0, max: 1 }] }
] };
var drums = { id: 't2', name: 'Drums', kind: 'audio', real: true, clips: [], sends: [], devices: [] };
var pureMidi = { id: 'm1', name: 'MIDI Click', kind: 'midi', real: true, clips: [], sends: [], devices: [] };
var synthMidi = { id: 'm2', name: 'Synth Keys', kind: 'midi', real: true, clips: [], sends: [], devices: [
  { id: 's1', name: 'ACE Fluid Synth', kind: 'plugin', on: true, real: true, index: 0, params: [] }
] };
HX.S.session = { tracks: [vox, drums, pureMidi, synthMidi], returns: [], master: { id: 'm', name: 'Master', isMaster: true, clips: [], devices: [], sends: [] } };
HX.S.ui.trackId = 't1';
HX.S.ui.bottom = 'devices';
HX.mountDevices();

var sel = devEl.all(function (el) { return el.cls.indexOf('dev-sc-sel') >= 0; })[0];
var pill = devEl.all(function (el) { return el.cls.indexOf('dev-sc-pill') >= 0; })[0];
var optVals = sel.kids.map(function (o) { return o.attrs.value; });

function waitIdle() {
  var n = 0;
  return new Promise(function (ok) {
    (function step() {
      if (!HX.editBusy() || ++n > 50) ok();
      else Promise.resolve().then(step);
    })();
  });
}

// 1. Valid selection -> HX.commit / S.history undoable entry
sel.value = 't2';
sel.fire('change', {});
waitIdle().then(function () {
  var histLenAfterValid = HX.S.history.length;
  var histLabel = HX.S.history[0] && HX.S.history[0].label;
  var devAfterValid = { src: vox.devices[0].sidechainSourceId, on: vox.devices[0].sidechainOn, pillOn: pill.cls.indexOf('on') >= 0, sw: vox.devices[0].params[0].v };

  // 2. Failing selection -> rolls back UI & state to 't2', keeps history clean
  rejectNext = true;
  sel.value = 'm2';
  sel.fire('change', {});
  return waitIdle().then(function () {
    var afterFail = {
      src: vox.devices[0].sidechainSourceId,
      on: vox.devices[0].sidechainOn,
      selVal: sel.value,
      pillOn: pill.cls.indexOf('on') >= 0,
      sw: vox.devices[0].params[0].v,
      histLen: HX.S.history.length,
    };

    // 3. Undo restores '' and calls plugin_set_sidechain('none')
    rejectNext = false;
    return HX.undo().then(function () {
      var afterUndo = {
        src: vox.devices[0].sidechainSourceId,
        on: vox.devices[0].sidechainOn,
        selVal: sel.value,
        pillOn: pill.cls.indexOf('on') >= 0,
        sw: vox.devices[0].params[0].v,
        histLen: HX.S.history.length,
        futLen: HX.S.future.length,
      };
      print(JSON.stringify({
        optVals: optVals,
        histLenAfterValid: histLenAfterValid,
        histLabel: histLabel,
        devAfterValid: devAfterValid,
        afterFail: afterFail,
        afterUndo: afterUndo,
        scCalls: scCalls,
        toasts: toasts,
      }));
    });
  });
});
""",
            [],
        )
        # Pure MIDI track 'm1' excluded; audio 't2' and synth-equipped 'm2' included
        self.assertEqual(r["optVals"], ["", "t2", "m2"])
        self.assertEqual(r["histLenAfterValid"], 1)
        self.assertIn("Drums", r["histLabel"])
        self.assertEqual(r["devAfterValid"], {"src": "t2", "on": True, "pillOn": True, "sw": 1})
        # Rolled back cleanly to 't2' on error without adding failed undo step
        self.assertEqual(r["afterFail"], {"src": "t2", "on": True, "selVal": "t2", "pillOn": True, "sw": 1, "histLen": 1})
        self.assertTrue(any("no audio to send" in t for t in r["toasts"]), r["toasts"])
        # Undo restored '' (internal) and sent 'none'
        self.assertEqual(r["afterUndo"], {"src": "", "on": False, "selVal": "", "pillOn": False, "sw": 0, "histLen": 0, "futLen": 1})
        set_calls = [c for c in r["scCalls"] if c["name"] == "plugin_set_sidechain"]
        self.assertEqual(set_calls[-1]["args"]["source_track_id"], "none")

        # Part 2: Fallback path without store.js / HX.opHandlers
        r2 = run_js(
            self,
            r"""
var requestAnimationFrame = function () {};
var devEl = document.createElement('div'); devEl.id = 'devices';
var devSub = document.createElement('span'); devSub.id = 'devSub';
document.body.append(devEl);
HX.$ = function (s) { return s === '#devices' ? devEl : s === '#devSub' ? devSub : null; };
HX.$$ = function (s, root) { return (root || devEl).querySelectorAll(s); };
HX.clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
HX.fitCanvas = function () { return { clearRect: function () {}, beginPath: function () {}, moveTo: function () {}, lineTo: function () {}, stroke: function () {}, fill: function () {}, closePath: function () {}, fillText: function () {}, setLineDash: function () {} }; };
HX.css = function () { return '#aaa'; };
HX.prefs = { get: function (k, d) { return d; }, set: function () {} };
var loadCalls = 0;
HX.loadDeviceParams = function () { loadCalls++; };
HX.liveEngine = {};
HX.mcp = {
  connected: true,
  tools: ['plugin_set_sidechain'],
  has: function (n) { return this.tools.indexOf(n) >= 0; },
  call: function (name) {
    if (name === 'plugin_set_sidechain') return Promise.reject(new Error('The source has no audio to send'));
    return Promise.resolve({});
  },
};
HX.S = { ui: { bottom: 'devices', trackId: 't1' }, session: null };
"""
            + "\n"
            + (Path(APP / "js" / "devices.js").read_text(encoding="utf-8"))
            + r"""
var vox = { id: 't1', name: 'Vox', kind: 'audio', real: true, clips: [], sends: [], devices: [
  { id: 'c1', name: 'ACE Compressor', kind: 'comp', on: true, real: true, index: 0, loaded: true, params: [{ n: 'Sidechain', v: 0, min: 0, max: 1 }] }
] };
var badTrack = { id: 't2', name: 'Broken', kind: 'audio', real: true, clips: [], sends: [], devices: [] };
HX.S.session = { tracks: [vox, badTrack], returns: [], master: { id: 'm', name: 'Master', isMaster: true, clips: [], devices: [], sends: [] } };
HX.track = function (id) { return HX.S.session.tracks.find(function (x) { return x.id === id; }); };
HX.allTracks = function () { return HX.S.session.tracks; };
HX.mountDevices();
var sel = devEl.all(function (el) { return el.cls.indexOf('dev-sc-sel') >= 0; })[0];
var pill = devEl.all(function (el) { return el.cls.indexOf('dev-sc-pill') >= 0; })[0];
sel.value = 't2';
sel.fire('change', {});
Promise.resolve().then(function () {}).then(function () {
  print(JSON.stringify({
    hasOpHandlers: !!HX.opHandlers,
    src: vox.devices[0].sidechainSourceId,
    on: vox.devices[0].sidechainOn,
    selVal: sel.value,
    pillOn: pill.cls.indexOf('on') >= 0,
    sw: vox.devices[0].params[0].v,
    loadCalls: loadCalls,
    toasts: toasts,
  }));
});
""",
            [],
        )
        self.assertFalse(r2["hasOpHandlers"])
        self.assertEqual(r2["src"], "")
        self.assertFalse(r2["on"])
        self.assertEqual(r2["selVal"], "")
        self.assertFalse(r2["pillOn"])
        self.assertEqual(r2["sw"], 0)
        self.assertEqual(r2["loadCalls"], 1)
        self.assertTrue(any("no audio to send" in t for t in r2["toasts"]))


if __name__ == "__main__":
    unittest.main()
