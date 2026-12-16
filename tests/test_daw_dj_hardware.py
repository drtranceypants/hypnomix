"""Tests for HypnoMix Studio DJ Mode Photorealistic Hardware Console & Craft
(hypnomix/app/daw/js/dj_hardware.js + hypnomix/app/daw/css/dj_hardware.css).
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests.test_repo_rules import names_in

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
JS_PATH = DAW / "js" / "dj_hardware.js"
CSS_PATH = DAW / "css" / "dj_hardware.css"


DOM_HARNESS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var _rafId = 1;
var _rafQueue = new Map();
var _cancelledRafs = [];
window.requestAnimationFrame = function (fn) {
  var id = _rafId++;
  _rafQueue.set(id, fn);
  return id;
};
window.cancelAnimationFrame = function (id) {
  _cancelledRafs.push(id);
  _rafQueue.delete(id);
};
var _winListeners = {};
window.addEventListener = function (ev, fn) {
  (_winListeners[ev] = _winListeners[ev] || []).push(fn);
};
window.removeEventListener = function (ev, fn) {
  if (!_winListeners[ev]) return;
  _winListeners[ev] = _winListeners[ev].filter(function (f) { return f !== fn; });
};

var _lsStore = {};
var localStorage = {
  getItem: function (k) { return Object.prototype.hasOwnProperty.call(_lsStore, k) ? _lsStore[k] : null; },
  setItem: function (k, v) { _lsStore[k] = String(v); },
  removeItem: function (k) { delete _lsStore[k]; },
};
global.localStorage = localStorage;

function ClassList(el) {
  this._el = el;
  this._set = new Set();
}
ClassList.prototype.add = function () {
  for (var i = 0; i < arguments.length; i++) {
    if (arguments[i]) this._set.add(String(arguments[i]));
  }
};
ClassList.prototype.remove = function () {
  for (var i = 0; i < arguments.length; i++) this._set.delete(String(arguments[i]));
};
ClassList.prototype.toggle = function (name, force) {
  var on = force === undefined ? !this._set.has(name) : !!force;
  if (on) this._set.add(name); else this._set.delete(name);
  return on;
};
ClassList.prototype.contains = function (name) { return this._set.has(String(name)); };

function StyleObj() { this._props = {}; }
StyleObj.prototype.setProperty = function (k, v) { this._props[k] = String(v); };
StyleObj.prototype.getPropertyValue = function (k) { return this._props[k] || ''; };

function FakeNode(tag, ns) {
  this.nodeType = 1;
  this.tagName = String(tag || 'div').toUpperCase();
  this.namespaceURI = ns || null;
  this.children = [];
  this.parentNode = null;
  this.attrs = {};
  this.listeners = {};
  this.style = new StyleObj();
  this.classList = new ClassList(this);
  this.textContent = '';
  this.hidden = false;
  this.width = 140;
  this.height = 68;
}
Object.defineProperty(FakeNode.prototype, 'id', {
  get: function () { return this.attrs.id || ''; },
  set: function (v) { this.attrs.id = String(v); },
});
Object.defineProperty(FakeNode.prototype, 'nextSibling', {
  get: function () {
    if (!this.parentNode) return null;
    var idx = this.parentNode.children.indexOf(this);
    return idx >= 0 && idx + 1 < this.parentNode.children.length ? this.parentNode.children[idx + 1] : null;
  },
});
Object.defineProperty(FakeNode.prototype, 'firstChild', {
  get: function () { return this.children[0] || null; },
});
FakeNode.prototype.setAttribute = function (k, v) {
  this.attrs[k] = String(v);
  if (k === 'class') {
    var self = this;
    this.classList._set.clear();
    String(v).split(/\s+/).filter(Boolean).forEach(function (c) { self.classList.add(c); });
  }
};
FakeNode.prototype.getAttribute = function (k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; };
FakeNode.prototype.appendChild = function (c) {
  if (!c) return c;
  if (c.parentNode && c.parentNode.removeChild) c.parentNode.removeChild(c);
  c.parentNode = this;
  this.children.push(c);
  return c;
};
FakeNode.prototype.append = function () {
  for (var i = 0; i < arguments.length; i++) {
    var k = arguments[i];
    if (k == null) continue;
    if (typeof k === 'string') { this.textContent += k; continue; }
    if (k.nodeType === 3) { this.textContent += k.textContent; continue; }
    this.appendChild(k);
  }
};
FakeNode.prototype.prepend = function (k) {
  if (!k) return;
  if (typeof k === 'string') { this.textContent = k + this.textContent; return; }
  if (k.parentNode && k.parentNode.removeChild) k.parentNode.removeChild(k);
  k.parentNode = this;
  this.children.unshift(k);
};
FakeNode.prototype.insertBefore = function (newNode, refNode) {
  if (!refNode) return this.appendChild(newNode);
  var idx = this.children.indexOf(refNode);
  if (idx < 0) return this.appendChild(newNode);
  if (newNode.parentNode && newNode.parentNode.removeChild) newNode.parentNode.removeChild(newNode);
  newNode.parentNode = this;
  this.children.splice(idx, 0, newNode);
  return newNode;
};
FakeNode.prototype.removeChild = function (c) {
  var idx = this.children.indexOf(c);
  if (idx >= 0) { this.children.splice(idx, 1); c.parentNode = null; }
  return c;
};
FakeNode.prototype.addEventListener = function (ev, fn) {
  (this.listeners[ev] = this.listeners[ev] || []).push(fn);
};
FakeNode.prototype.dispatchEvent = function (ev) {
  var type = ev && ev.type;
  if (!ev.preventDefault) ev.preventDefault = function () {};
  if (!ev.stopPropagation) ev.stopPropagation = function () {};
  if (!ev.target) ev.target = this;
  (this.listeners[type] || []).slice().forEach(function (fn) { fn(ev); });
};
FakeNode.prototype.getBoundingClientRect = function () { return { left: 100, top: 100, width: 160, height: 160 }; };
FakeNode.prototype.focus = function () {};
FakeNode.prototype.getContext = function () {
  var calls = this._ctxCalls = (this._ctxCalls || []);
  return new Proxy({}, {
    get: function (_, prop) {
      return function () { calls.push(prop); };
    },
    set: function () { return true; },
  });
};

function matchCompound(node, part) {
  if (!node || node.nodeType !== 1) return false;
  var rest = part.trim();
  var tagM = rest.match(/^[a-zA-Z0-9-]+/);
  if (tagM) {
    if (node.tagName.toLowerCase() !== tagM[0].toLowerCase()) return false;
    rest = rest.slice(tagM[0].length);
  }
  while (rest.length) {
    if (rest[0] === '.') {
      var cm = rest.match(/^\.([a-zA-Z0-9_-]+)/);
      if (!cm || !node.classList.contains(cm[1])) return false;
      rest = rest.slice(cm[0].length);
    } else if (rest[0] === '#') {
      var im = rest.match(/^#([a-zA-Z0-9_-]+)/);
      if (!im || node.id !== im[1]) return false;
      rest = rest.slice(im[0].length);
    } else if (rest[0] === '[') {
      var am = rest.match(/^\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/);
      if (!am) return false;
      var val = node.getAttribute(am[1]);
      if (am[2] !== undefined ? val !== am[2] : val === null) return false;
      rest = rest.slice(am[0].length);
    } else {
      return false;
    }
  }
  return true;
}
function matchSimple(node, sel) {
  var parts = sel.trim().split(/\s+/);
  if (!matchCompound(node, parts[parts.length - 1])) return false;
  var cur = node.parentNode;
  for (var i = parts.length - 2; i >= 0; i--) {
    while (cur && !matchCompound(cur, parts[i])) cur = cur.parentNode;
    if (!cur) return false;
    cur = cur.parentNode;
  }
  return true;
}
function walkNodes(root, pred, out) {
  out = out || [];
  (root.children || []).forEach(function (c) {
    if (pred(c)) out.push(c);
    walkNodes(c, pred, out);
  });
  return out;
}
FakeNode.prototype.querySelectorAll = function (sel) {
  return walkNodes(this, function (n) { return matchSimple(n, sel); });
};
FakeNode.prototype.querySelector = function (sel) {
  return this.querySelectorAll(sel)[0] || null;
};

var document = {
  createElement: function (tag) { return new FakeNode(tag); },
  createElementNS: function (ns, tag) { return new FakeNode(tag, ns); },
  createTextNode: function (txt) { return { nodeType: 3, textContent: String(txt) }; },
};
global.document = document;

var _subs = {};
var _emitted = [];
var _transportCalls = [];
var HX = window.HX = {
  S: { session: { tempo: 124, playing: false, master: { id: 'master', name: 'Master' } } },
  T: { playing: false },
  on: function (ev, fn) {
    (_subs[ev] = _subs[ev] || []).push(fn);
    return function () { _subs[ev] = (_subs[ev] || []).filter(function (f) { return f !== fn; }); };
  },
  emit: function (ev, data) {
    _emitted.push([ev, data]);
    (_subs[ev] || []).slice().forEach(function (f) { f(data); });
  },
  transport: {
    play: function () { _transportCalls.push('play'); },
    stop: function () { _transportCalls.push('stop'); },
  },
};
"""


def run_node_vm(case, body_js):
    cmd = _jscheck.need_runner(case)
    if Path(cmd[0]).name != "node":
        node = shutil.which("node")
        if not node:
            case.skipTest("node is required for DOM VM tests")
        cmd = [node]
    src = (
        DOM_HARNESS
        + "\n"
        + JS_PATH.read_text(encoding="utf-8")
        + "\n;(function(){\n"
        + body_js
        + "\n})();\n"
    )
    with tempfile.TemporaryDirectory() as td:
        script_file = Path(td) / "dj_hw_test.js"
        script_file.write_text(src, encoding="utf-8")
        res = subprocess.run(cmd + [str(script_file)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    case.assertEqual(res.returncode, 0, f"Node failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}")
    return json.loads(res.stdout.strip().splitlines()[-1])


class DjHardwareStaticTests(unittest.TestCase):
    def test_files_exist(self):
        self.assertTrue(JS_PATH.is_file(), f"Missing {JS_PATH}")
        self.assertTrue(CSS_PATH.is_file(), f"Missing {CSS_PATH}")

    def test_node_syntax_check(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        res = subprocess.run([node, "--check", str(JS_PATH)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_strict_csp_and_no_forbidden_names(self):
        js = JS_PATH.read_text(encoding="utf-8")
        css = CSS_PATH.read_text(encoding="utf-8")

        self.assertIn("'use strict';", js)
        self.assertIn("HX.djHardware", js)
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("outerHTML", js)
        self.assertNotRegex(js, r"\beval\s*\(")
        self.assertNotRegex(js, r"\bnew\s+Function\b")
        self.assertNotRegex(js, r"""setAttribute\(\s*['"]on""")
        self.assertNotRegex(js, r"""\bon[a-z]+\s*=""")

        self.assertEqual(names_in(js), set(), "dj_hardware.js contains forbidden commercial/song names")
        self.assertEqual(names_in(css), set(), "dj_hardware.css contains forbidden commercial/song names")

    def test_all_hw_webp_assets_and_themes_referenced_in_css(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        expected_assets = [
            "panel-aluminum.webp",
            "panel-silver.webp",
            "cheek-walnut.webp",
            "knob-cnc-dark.webp",
            "knob-cnc-silver.webp",
            "fader-cap.webp",
            "jog-platter.webp",
            "lamp-amber.webp",
            "jack-35mm.webp",
        ]
        for asset in expected_assets:
            self.assertIn(f"../assets/hw/{asset}", css, f"Missing CSS asset reference: {asset}")

        # Verify theme support, scaling, container query, and overflow protection
        self.assertIn('[data-dj-theme="retro"]', css)
        self.assertIn('[data-dj-theme="club"]', css)
        self.assertIn('[data-dj-theme="neon"]', css)
        self.assertIn('[data-dj-theme="studio"]', css)
        self.assertIn("--dj-ui", css)
        self.assertIn("@container dj", css)
        self.assertIn("clamp(", css)
        self.assertIn("overflow-x: hidden", css)


class DjHardwareDomVmTests(unittest.TestCase):
    def test_mount_structure_and_idempotency(self):
        out = run_node_vm(self, r"""
var viewDj = document.createElement('div');
viewDj.classList.add('view-dj');
var bar = document.createElement('div');
bar.classList.add('dj-bar');
var knobs = document.createElement('div');
knobs.classList.add('dj-panel');
knobs.classList.add('dj-knobs-panel');
viewDj.appendChild(bar);
viewDj.appendChild(knobs);

var m1 = HX.djHardware.mount(viewDj);
var m2 = HX.djHardware.mount(viewDj);

var panels = viewDj.querySelectorAll('.dj-hw-decks-panel');
var childrenClasses = viewDj.children.map(function (c) { return c.getAttribute('class') || Array.from(c.classList._set).join(' '); });
var jods = viewDj.querySelectorAll('.dj-jog-wrap');
var plays = viewDj.querySelectorAll('[data-deck-play]');
var cues = viewDj.querySelectorAll('[data-deck-cue]');
var syncs = viewDj.querySelectorAll('[data-deck-sync]');
var hotcues = viewDj.querySelectorAll('[data-hotcue]');
var eqKnobs = viewDj.querySelectorAll('[data-hw-param]');
var xfaders = viewDj.querySelectorAll('[data-hw-crossfader]');
var vus = viewDj.querySelectorAll('.dj-hw-vu');
var crts = viewDj.querySelectorAll('.dj-hw-crt-canvas');

console.log(JSON.stringify({
  sameEl: m1.el === m2.el,
  hasHwClass: viewDj.classList.contains('hx-dj-hw'),
  panelCount: panels.length,
  insertAfterBar: viewDj.children[0] === bar && viewDj.children[1] === m1.el && viewDj.children[2] === knobs,
  jogs: jods.length,
  plays: plays.length,
  cues: cues.length,
  syncs: syncs.length,
  hotcues: hotcues.length,
  eqKnobs: eqKnobs.length,
  xfaders: xfaders.length,
  vus: vus.length,
  crts: crts.length,
  crtPainted: crts[0] && (crts[0]._ctxCalls || []).length > 0,
  bpmText: viewDj.querySelector('.dj-hw-hdr-bpm').textContent,
}));
""")
        self.assertTrue(out["sameEl"])
        self.assertTrue(out["hasHwClass"])
        self.assertEqual(out["panelCount"], 1)
        self.assertTrue(out["insertAfterBar"])
        self.assertEqual(out["jogs"], 2)
        self.assertEqual(out["plays"], 2)
        self.assertEqual(out["cues"], 2)
        self.assertEqual(out["syncs"], 2)
        self.assertEqual(out["hotcues"], 8)
        self.assertEqual(out["eqKnobs"], 8)
        self.assertEqual(out["xfaders"], 1)
        self.assertEqual(out["vus"], 3)
        self.assertEqual(out["crts"], 1)
        self.assertTrue(out["crtPainted"])
        self.assertIn("124.0", out["bpmText"])

    def test_crossfader_clamping_and_event_emission(self):
        out = run_node_vm(self, r"""
var viewDj = document.createElement('div');
HX.djHardware.mount(viewDj);
var xf = viewDj.querySelector('[data-hw-crossfader]');

var rLow = HX.djHardware.setCrossfader(-2.5);
var ariaLow = xf.getAttribute('aria-valuenow');
var rHigh = HX.djHardware.setCrossfader(4.2);
var ariaHigh = xf.getAttribute('aria-valuenow');
var rMid = HX.djHardware.setCrossfader(0.35);
var xfadeVar = xf.style.getPropertyValue('--xfade');
var rNan = HX.djHardware.setCrossfader(NaN);

var events = _emitted.filter(function (e) { return e[0] === 'dj-crossfader'; }).map(function (e) { return e[1]; });

console.log(JSON.stringify({
  rLow: rLow, ariaLow: ariaLow,
  rHigh: rHigh, ariaHigh: ariaHigh,
  rMid: rMid, xfadeVar: xfadeVar,
  rNan: rNan,
  events: events,
  stateXf: HX.djHardware.getState().crossfader,
}));
""")
        self.assertEqual(out["rLow"], -1)
        self.assertEqual(out["ariaLow"], "-1")
        self.assertEqual(out["rHigh"], 1)
        self.assertEqual(out["ariaHigh"], "1")
        self.assertEqual(out["rMid"], 0.35)
        self.assertEqual(out["xfadeVar"], "67.50%")
        self.assertEqual(out["rNan"], 0.35)
        self.assertEqual(out["events"], [-1, 1, 0.35])
        self.assertEqual(out["stateXf"], 0.35)

    def test_play_cue_sync_hotcues_and_jog_nudge(self):
        out = run_node_vm(self, r"""
var viewDj = document.createElement('div');
HX.djHardware.mount(viewDj);

// 1. Toggle Play on Deck A bridges transport; Deck B stays independent
var playA1 = HX.djHardware.togglePlay('A');
var playB1 = HX.djHardware.togglePlay('B');
var playBtnB = viewDj.querySelector('[data-deck-play="B"]');
var playBtnBActive = playBtnB.classList.contains('active');
var playA2 = HX.djHardware.togglePlay('A');

// 2. Sync Deck B to Deck A's BPM
HX.djHardware.setState({ A: { bpm: 132, pitchPct: 0 }, B: { bpm: 128, pitchPct: 0 } });
var syncedBpm = HX.djHardware.syncDeck('B');

// 3. Hot cues: arm at 0, trigger, and Shift+click clear
HX.djHardware.nudgeJog('A', 90);
var nudgeAngle = HX.djHardware.getState().A.angleDeg;
var platter = viewDj.querySelector('.deck-a .dj-jog-platter');
var platterVar = platter.style.getPropertyValue('--jog-angle');

var hcPad = viewDj.querySelector('.deck-a [data-hotcue="0"]');
hcPad.dispatchEvent({ type: 'click', shiftKey: false });
var afterSet = HX.djHardware.getState().A.hotCues[0];
var armedAfterSet = hcPad.classList.contains('armed');

// Advance jog further then trigger hot cue 0 to jump back
HX.djHardware.nudgeJog('A', 180);
hcPad.dispatchEvent({ type: 'click', shiftKey: false });
var afterTrigger = HX.djHardware.getState().A.hotCues[0];

// Shift+click clears hot cue 0
hcPad.dispatchEvent({ type: 'click', shiftKey: true });
var afterClear = HX.djHardware.getState().A.hotCues[0];
var armedAfterClear = hcPad.classList.contains('armed');

// Cue pauses playing deck B
HX.djHardware.triggerCue('B');
var bPlayingAfterCue = HX.djHardware.getState().B.playing;

console.log(JSON.stringify({
  playA1: playA1, playB1: playB1, playA2: playA2,
  playBtnBActive: playBtnBActive,
  playBtnBAfterCue: playBtnB.classList.contains('active'),
  transportCalls: _transportCalls,
  syncedBpm: syncedBpm,
  pitchB: HX.djHardware.getState().B.pitchPct,
  nudgeAngle: nudgeAngle,
  platterVar: platterVar,
  afterSet: afterSet,
  armedAfterSet: armedAfterSet,
  afterTrigger: afterTrigger,
  afterClear: afterClear,
  armedAfterClear: armedAfterClear,
  bPlayingAfterCue: bPlayingAfterCue,
}));
""")
        self.assertTrue(out["playA1"])
        self.assertTrue(out["playB1"])
        self.assertFalse(out["playA2"])
        self.assertTrue(out["playBtnBActive"])
        self.assertFalse(out["playBtnBAfterCue"])
        self.assertEqual(out["transportCalls"], ["play", "stop"])
        self.assertAlmostEqual(out["syncedBpm"], 132.0, places=1)
        self.assertAlmostEqual(out["pitchB"], 3.13, places=1)
        self.assertEqual(out["nudgeAngle"], 90)
        self.assertEqual(out["platterVar"], "90.00deg")
        self.assertIsNotNone(out["afterSet"])
        self.assertGreater(out["afterSet"], 0)
        self.assertTrue(out["armedAfterSet"])
        self.assertEqual(out["afterTrigger"], out["afterSet"])
        self.assertIsNone(out["afterClear"])
        self.assertFalse(out["armedAfterClear"])
        self.assertFalse(out["bPlayingAfterCue"])

    def test_collapse_toggle_crt_integration_and_destroy(self):
        out = run_node_vm(self, r"""
var crtDestroyed = false;
var crtMountedCalls = 0;
HX.crtMeters = {
  mount: function (container, track, device, opts) {
    crtMountedCalls++;
    var box = document.createElement('div');
    box.classList.add('hx-crt-widget');
    container.append(box);
    return {
      el: box,
      destroy: function () { crtDestroyed = true; if (box.parentNode) box.parentNode.removeChild(box); },
    };
  },
};

var viewDj = document.createElement('div');
var inst = HX.djHardware.mount(viewDj);
var collapseBtn = viewDj.querySelector('.dj-hw-collapse-btn');
var grid = viewDj.querySelector('.dj-hw-grid');
var panel = viewDj.querySelector('.dj-hw-decks-panel');

// Hidden by default so DJ effects knobs take the full screen
var hiddenByDefault = HX.djHardware.getState().collapsed && panel.hidden && grid.hidden;

// First click expands decks
collapseBtn.dispatchEvent({ type: 'click' });
var expandedAfterClick = !HX.djHardware.getState().collapsed && !panel.hidden && !grid.hidden;
var lsExpanded = localStorage.getItem('hx.djHwDecksCollapsed');

// Second click hides decks again
collapseBtn.dispatchEvent({ type: 'click' });
var collapsedAfterClick = HX.djHardware.getState().collapsed;
var gridHidden = grid.hidden && panel.hidden;
var lsStored = localStorage.getItem('hx.djHwDecksCollapsed');

// Exercise EQ knob dblclick reset + arrow key
var eqDial = viewDj.querySelector('[data-deck="A"][data-hw-param="eqLow"]');
eqDial.dispatchEvent({ type: 'keydown', key: 'ArrowUp', shiftKey: false });
var eqAfterArrow = HX.djHardware.getState().A.eqLow;
eqDial.dispatchEvent({ type: 'dblclick' });
var eqAfterDbl = HX.djHardware.getState().A.eqLow;

// Start playback to ensure rAF is active, then destroy cleanly
HX.djHardware.togglePlay('A');
inst.destroy();

console.log(JSON.stringify({
  crtMountedCalls: crtMountedCalls,
  crtDestroyed: crtDestroyed,
  hiddenByDefault: hiddenByDefault,
  lsExpanded: lsExpanded,
  collapsedAfterClick: collapsedAfterClick,
  gridHidden: gridHidden,
  lsStored: lsStored,
  expandedAfterClick: expandedAfterClick,
  eqAfterArrow: eqAfterArrow,
  eqAfterDbl: eqAfterDbl,
  panelCountAfterDestroy: viewDj.querySelectorAll('.dj-hw-decks-panel').length,
  hasHwClassAfterDestroy: viewDj.classList.contains('hx-dj-hw'),
  rafQueueAfterDestroy: _rafQueue.size,
  cancelledCount: _cancelledRafs.length,
}));
""")
        self.assertEqual(out["crtMountedCalls"], 1)
        self.assertTrue(out["crtDestroyed"])
        self.assertTrue(out["hiddenByDefault"])
        self.assertEqual(out["lsExpanded"], "0")
        self.assertTrue(out["collapsedAfterClick"])
        self.assertTrue(out["gridHidden"])
        self.assertEqual(out["lsStored"], "1")
        self.assertTrue(out["expandedAfterClick"])
        self.assertAlmostEqual(out["eqAfterArrow"], 0.55, places=2)
        self.assertEqual(out["eqAfterDbl"], 0.5)
        self.assertEqual(out["panelCountAfterDestroy"], 0)
        self.assertFalse(out["hasHwClassAfterDestroy"])
        self.assertEqual(out["rafQueueAfterDestroy"], 0)
        self.assertGreaterEqual(out["cancelledCount"], 1)

    def test_pointer_drag_jog_crossfader_eq_pitch_and_raf_tick(self):
        out = run_node_vm(self, r"""
var viewDj = document.createElement('div');
HX.djHardware.mount(viewDj);

// Pitch nudge buttons on Deck A
var pitchBtns = viewDj.querySelectorAll('.deck-a .dj-hw-pitch-btn');
pitchBtns[2].dispatchEvent({ type: 'click', shiftKey: false }); // +0.5%
var pitchUp = HX.djHardware.getState().A.pitchPct;
pitchBtns[1].dispatchEvent({ type: 'click', shiftKey: false }); // reset 0%
var pitchReset = HX.djHardware.getState().A.pitchPct;

// EQ knob vertical drag (start at y=100, drag up to y=40 -> +60px / 120 = +0.5 -> clamped to 1.0)
var eqDial = viewDj.querySelector('[data-deck="B"][data-hw-param="filter"]');
eqDial.dispatchEvent({ type: 'pointerdown', button: 0, clientX: 100, clientY: 100, pointerId: 1 });
(_winListeners.pointermove || []).forEach(function (fn) { fn({ clientX: 100, clientY: 70, shiftKey: false }); });
var eqAfterDrag = HX.djHardware.getState().B.filter;
(_winListeners.pointerup || []).forEach(function (fn) { fn({ clientX: 100, clientY: 70 }); });

// Crossfader horizontal drag & dblclick center reset
var xf = viewDj.querySelector('[data-hw-crossfader]');
xf.getBoundingClientRect = function () { return { left: 0, top: 0, width: 200, height: 30 }; };
xf.dispatchEvent({ type: 'pointerdown', button: 0, clientX: 150, clientY: 15, pointerId: 2 });
var xfAfterClick = HX.djHardware.getState().crossfader;
(_winListeners.pointerup || []).forEach(function (fn) { fn({ clientX: 150, clientY: 15 }); });
xf.dispatchEvent({ type: 'dblclick' });
var xfAfterDbl = HX.djHardware.getState().crossfader;

// Jog wheel circular pointer drag + rAF spin tick
var jog = viewDj.querySelector('.deck-a .dj-jog-wrap');
// Center of FakeNode rect is (180, 180). Start at 3 o'clock (240, 180), move to 6 o'clock (180, 240) = +90 deg
jog.dispatchEvent({ type: 'pointerdown', button: 0, clientX: 240, clientY: 180, pointerId: 3 });
(_winListeners.pointermove || []).forEach(function (fn) { fn({ clientX: 180, clientY: 240 }); });
var angleAfterDrag = HX.djHardware.getState().A.angleDeg;
(_winListeners.pointerup || []).forEach(function (fn) { fn({ clientX: 180, clientY: 240 }); });

// Trigger playback and execute one rAF frame
HX.djHardware.togglePlay('A');
var firstRaf = _rafQueue.values().next().value;
if (firstRaf) firstRaf(performance.now() + 50);
var angleAfterRaf = HX.djHardware.getState().A.angleDeg;
var litLedsA = viewDj.querySelectorAll('.dj-hw-vu[data-vu="A"] .dj-hw-vu-seg.on').length;

console.log(JSON.stringify({
  pitchUp: pitchUp,
  pitchReset: pitchReset,
  eqAfterDrag: eqAfterDrag,
  xfAfterClick: xfAfterClick,
  xfAfterDbl: xfAfterDbl,
  angleAfterDrag: angleAfterDrag,
  angleAfterRaf: angleAfterRaf,
  litLedsA: litLedsA,
}));
""")
        self.assertAlmostEqual(out["pitchUp"], 0.5, places=2)
        self.assertEqual(out["pitchReset"], 0)
        self.assertAlmostEqual(out["eqAfterDrag"], 0.75, places=2)
        self.assertAlmostEqual(out["xfAfterClick"], 0.5, places=2)
        self.assertEqual(out["xfAfterDbl"], 0)
        self.assertAlmostEqual(out["angleAfterDrag"], 90.0, places=1)
        self.assertGreater(out["angleAfterRaf"], out["angleAfterDrag"])
        self.assertGreater(out["litLedsA"], 0)


DJ_JS_PATH = DAW / "js" / "dj.js"


class DjPadHotkeysAndScrub(unittest.TestCase):
    """Midnight ratchet wave 1 (lane 6): DJ Mode's pad hotkeys 1..8 and the Track Player scrub bar.

    - a pad engaged from the keyboard is released by the key that engaged it, whatever Shift did in between
      (letting go of '1' with Shift down reports '!' and used to leave the pad stuck on)
    - the hotkeys follow the physical number row, so they work on layouts with the digits behind Shift (AZERTY)
    - a dialog over the deck keeps its own keys
    - a cancelled scrub drag removes its move listener (it used to keep relocating the playhead for ever)
    """

    def _hotkey_block(self):
        js = DJ_JS_PATH.read_text(encoding="utf-8")
        start = js.index("const padKeysDown = new Map();")
        end = js.index("window.addEventListener('blur', () => padKeysDown.clear());", start)
        return js[start:end] + "window.addEventListener('blur', () => padKeysDown.clear());"

    def _run(self, body):
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        script = r"""
var listeners = {};
var window = { addEventListener: function (ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); } };
var fire = function (ev, e) { e.preventDefault = function () { e.prevented = true; }; (listeners[ev] || []).forEach(function (fn) { fn(e); }); return e; };
var PADS = [1, 2, 3, 4, 5, 6, 7, 8].map(function (n) { return { id: 'pad' + n, key: String(n) }; });
var PAD_BY_KEY = new Map(PADS.map(function (p) { return [p.key, p]; }));
var state = { activePads: {}, midiLearn: false };
var modal = false, inDj = true;
var HX = { modalOpen: function () { return modal; } };
var inDjView = function () { return inDj; };
var log = [];
var engagePad = function (id) { state.activePads[id] = true; log.push('+' + id); };
var releasePad = function (id) { delete state.activePads[id]; log.push('-' + id); };
""" + self._hotkey_block() + "\n" + body
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(script, encoding="utf-8")
            r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_shift_between_key_down_and_key_up_does_not_leave_a_pad_stuck(self):
        out = self._run(r"""
fire('keydown', { key: '1', code: 'Digit1' });
var heldAfterDown = Object.keys(state.activePads);
fire('keyup', { key: '!', code: 'Digit1', shiftKey: true });       // Shift went down while the pad key was held
console.log(JSON.stringify({ heldAfterDown: heldAfterDown, heldAfterUp: Object.keys(state.activePads), log: log }));
""")
        self.assertEqual(out["heldAfterDown"], ["pad1"])
        self.assertEqual(out["heldAfterUp"], [], "the pad must be released by the physical key that engaged it")
        self.assertEqual(out["log"], ["+pad1", "-pad1"])

    def test_number_row_works_on_a_layout_with_digits_behind_shift(self):
        out = self._run(r"""
fire('keydown', { key: '&', code: 'Digit1' });                     // AZERTY: the unshifted 1 key types &
var down = Object.keys(state.activePads);
fire('keyup', { key: '&', code: 'Digit1' });
fire('keydown', { key: '7', code: 'Numpad7' });                    // the number pad still works by its character
var pad7 = Object.keys(state.activePads);
fire('keyup', { key: '7', code: 'Numpad7' });
console.log(JSON.stringify({ down: down, pad7: pad7, left: Object.keys(state.activePads) }));
""")
        self.assertEqual(out["down"], ["pad1"])
        self.assertEqual(out["pad7"], ["pad7"])
        self.assertEqual(out["left"], [])

    def test_a_dialog_text_field_other_view_or_modifier_keeps_the_pads_quiet(self):
        out = self._run(r"""
modal = true; fire('keydown', { key: '2', code: 'Digit2' }); modal = false;
fire('keydown', { key: '2', code: 'Digit2', target: { tagName: 'INPUT' } });
fire('keydown', { key: '2', code: 'Digit2', metaKey: true });
fire('keydown', { key: '@', code: 'Digit2', shiftKey: true });
fire('keydown', { key: '2', code: 'Digit2', repeat: true });
inDj = false; fire('keydown', { key: '2', code: 'Digit2' }); inDj = true;
var quiet = log.slice();
var e = fire('keydown', { key: '2', code: 'Digit2' });
console.log(JSON.stringify({ quiet: quiet, log: log, prevented: !!e.prevented }));
""")
        self.assertEqual(out["quiet"], [])
        self.assertEqual(out["log"], ["+pad2"])
        self.assertTrue(out["prevented"])

    def test_scrub_drag_cleans_up_on_cancel_and_blur(self):
        js = DJ_JS_PATH.read_text(encoding="utf-8")
        block = js[js.index("scrub.addEventListener('pointerdown'"):js.index("const tabBar = h('div.dj-tp-tabs'")]
        for ev in ("pointermove", "pointerup", "pointercancel", "blur"):
            self.assertIn(f"window.addEventListener('{ev}'", block)
            self.assertIn(f"window.removeEventListener('{ev}'", block)


if __name__ == "__main__":
    unittest.main()
