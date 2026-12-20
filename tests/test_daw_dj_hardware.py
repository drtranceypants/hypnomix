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
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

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
        res = subprocess.run(cmd + [str(script_file)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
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
        res = subprocess.run([node, "--check", str(JS_PATH)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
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
            r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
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



# ── Midnight ratchet wave 3 (lane 1): no animation loop runs while nothing can move ──────────────────────────────


class DjConsoleSleepsOutOfView(unittest.TestCase):
    """A deck left playing used to spin its platter sixty times a second behind the Arrangement, behind a hidden
    window and behind the Start screen. The loop now stops there and picks up again when the console is back."""

    def test_loop_stops_out_of_view_hidden_or_on_start_screen_and_wakes_on_return(self):
        out = run_node_vm(self, r"""
HX.S.ui = { view: 'dj' };
var docL = {};
document.hidden = false;
document.addEventListener = function (ev, fn) { (docL[ev] = docL[ev] || []).push(fn); };
document.removeEventListener = function (ev, fn) { docL[ev] = (docL[ev] || []).filter(function (f) { return f !== fn; }); };
var t = 1000;
var stepAll = function () { var q = Array.from(_rafQueue.entries()); _rafQueue.clear(); t += 16; q.forEach(function (e) { e[1](t); }); return q.length; };
var viewDj = document.createElement('div');
HX.djHardware.mount(viewDj);
HX.djHardware.togglePlay('A');
var r = {};
r.playingQueued = _rafQueue.size;
stepAll(); r.stillRunningInDj = _rafQueue.size;

HX.S.ui.view = 'arrange';
stepAll(); r.queuedInArrange = _rafQueue.size;
var angle = HX.djHardware.getState().A.angleDeg;
HX.S.ui.view = 'dj'; HX.emit('view', 'dj');
r.wokeOnView = _rafQueue.size;
stepAll(); r.spinsAgain = HX.djHardware.getState().A.angleDeg > angle;

document.hidden = true;
(docL.visibilitychange || []).forEach(function (f) { f(); });
r.queuedHidden = _rafQueue.size;
document.hidden = false;
(docL.visibilitychange || []).forEach(function (f) { f(); });
r.wokeVisible = _rafQueue.size;

HX.mode = 'noengine';
stepAll(); r.queuedStartScreen = _rafQueue.size;
HX.mode = 'demo'; HX.emit('mode', 'demo');
r.wokeOnMode = _rafQueue.size;

HX.djHardware.destroy();
r.viewSubsLeft = (_subs.view || []).length;
r.modeSubsLeft = (_subs.mode || []).length;
r.visibilityLeft = (docL.visibilitychange || []).length;
HX.djHardware.mount(viewDj);
HX.djHardware.mount(viewDj);
r.viewSubsAfterRemount = (_subs.view || []).length;
r.visibilityAfterRemount = (docL.visibilitychange || []).length;
console.log(JSON.stringify(r));
""")
        self.assertEqual(out["playingQueued"], 1)
        self.assertEqual(out["stillRunningInDj"], 1)
        self.assertEqual(out["queuedInArrange"], 0, "another view: the console loop must stop")
        self.assertEqual(out["wokeOnView"], 1, "back to DJ view: the loop must start again")
        self.assertTrue(out["spinsAgain"])
        self.assertEqual(out["queuedHidden"], 0, "a hidden window cancels the frame")
        self.assertEqual(out["wokeVisible"], 1)
        self.assertEqual(out["queuedStartScreen"], 0, "the Start screen stops the loop")
        self.assertEqual(out["wokeOnMode"], 1)
        self.assertEqual((out["viewSubsLeft"], out["modeSubsLeft"], out["visibilityLeft"]), (0, 0, 0), "destroy leaks no listener")
        self.assertEqual((out["viewSubsAfterRemount"], out["visibilityAfterRemount"]), (1, 1), "a re-mount binds once")


TRANSPORT_FRAME_HARNESS = r"""
var rafQ = [], rafSeq = 0, clock = 0;
function requestAnimationFrame(fn) { rafSeq++; rafQ.push({ id: rafSeq, fn: fn }); return rafSeq; }
function cancelAnimationFrame(id) { rafQ = rafQ.filter(function (r) { return r.id !== id; }); }
performance.now = function () { return clock; };
/* runs up to n frames, 16 ms apart; returns how many ran (the loop asleep: none) */
function step(n) { var ran = 0; for (var i = 0; i < n; i++) { var q = rafQ; rafQ = []; if (!q.length) break; clock += 16; q.forEach(function (r) { r.fn(clock); }); ran++; } return ran; }
HX.on = function (ev, f) { (subs[ev] = subs[ev] || []).push(f); return function () {}; };
HX.emit = function (ev, d) { (subs[ev] || []).slice().forEach(function (f) { f(d); }); (subs['*'] || []).slice().forEach(function (f) { f(ev, d); }); };
HX.mcp.connected = false;
document.hidden = false;
"""


def run_transport(case, body):
    """transport.js on test_daw_keys' stand-in page, with a frame clock the test steps by hand"""
    from tests.test_daw_keys import FAKE_DOM, TRACKS
    cmd = _jscheck.need_runner(case)
    js = DAW / "js"
    src = (FAKE_DOM + TRANSPORT_FRAME_HARNESS
           + "".join((js / f).read_text(encoding="utf-8") + "\n" for f in ("store.js", "transport.js"))
           + TRACKS + body)
    with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


class TransportFrameLoopSleepsWhenIdle(unittest.TestCase):
    """transport.js's frame loop was the last one running sixty times a second on an idle page. It now sleeps when
    nothing can move and wakes at once on play, locate, a view change, sound in a meter frame or the window coming back."""

    def test_idle_page_draws_no_frames_and_every_wake_source_starts_it(self):
        out = run_transport(self, r"""
HX.S.session.tempo = 120; HX.S.session.lengthBeats = 64; HX.S.session.sampleRate = 48000;
HX.S.session.loop = { on: false, start: 8, end: 16 };
var r = {};
r.bootFrames = step(600);                                    // stopped, meters at rest: a short tail, then asleep
r.asleep = !HX.frameLoop.running() && rafQ.length === 0;
clock += 10000; r.idleFramesIn10s = step(600);               // ten idle seconds: nothing drawn

HX.emit('meter-frame', { rolling: false });                  // the engine's silent stream does not wake it
r.silentMeterQueued = rafQ.length;
HX.S.session.tracks[0]._mt = { l: -12, r: -12 };
HX.emit('meter-frame', { rolling: false });                  // a live input while stopped does
r.loudMeterQueued = rafQ.length;
HX.S.session.tracks[0]._mt = null;
step(600);

HX.locate(8, true); r.locateQueued = rafQ.length; step(600);
HX.emit('view', 'mixer'); r.viewQueued = rafQ.length; step(600);

HX.T.playing = true; HX.T.anchorBeat = 0; HX.T.anchorT = clock; HX.emit('transport');
r.playFrames = step(900);                                    // playing: never sleeps
r.runningWhilePlaying = HX.frameLoop.running();

var m = HX.S.session.tracks[0].meter;                         // the stop leaves a loud meter: it falls back first
m.l = m.r = m.pk = m.pkL = m.pkR = -6; m.pkT = m.pkLT = m.pkRT = clock;
HX.T.stopBeat = HX.pos(); HX.T.playing = false; HX.emit('transport');
r.stopTailFrames = step(5000);
r.asleepAfterStop = !HX.frameLoop.running();
r.meterAtRest = m.l <= -99 && m.pk <= -99;

document.hidden = true; HX.emit('play'); r.hiddenQueued = rafQ.length;
document.hidden = false; (docL.visibilitychange || []).forEach(function (f) { f(); }); r.visibleQueued = rafQ.length; step(600);

HX.mode = 'noengine'; HX.emit('mode', 'noengine'); r.startScreenQueued = rafQ.length;
HX.mode = 'demo'; HX.emit('mode', 'demo'); r.leaveStartScreenQueued = rafQ.length; step(600);

(docL.pointerdown || []).forEach(function (f) { f({}); });   // a drag held still (auto-scroll at an edge) keeps it going
r.heldFrames = step(300);
(docL.pointerup || []).forEach(function (f) { f({}); });
r.afterReleaseFrames = step(300);

HX.arrange = HX.arrange || {}; HX.wakeFrame(); step(600);
HX.arrange.dirty = true; r.dirtyQueued = rafQ.length;           // the arrangement marking itself dirty wakes the loop
r.dirtyStillReads = HX.arrange.dirty === true;
step(600);
r.stats = HX.frameLoop.stats();
print(JSON.stringify(r));
""")
        self.assertLessEqual(out["bootFrames"], 10, "an idle page sleeps after a short tail")
        self.assertTrue(out["asleep"])
        self.assertEqual(out["idleFramesIn10s"], 0, "0 frames a second while idle")
        self.assertEqual(out["silentMeterQueued"], 0)
        self.assertEqual(out["loudMeterQueued"], 1)
        self.assertEqual(out["locateQueued"], 1)
        self.assertEqual(out["viewQueued"], 1)
        self.assertEqual(out["playFrames"], 900, "playing: every frame runs")
        self.assertTrue(out["runningWhilePlaying"])
        self.assertGreater(out["stopTailFrames"], 300, "it waits for the meters to fall back")
        self.assertLess(out["stopTailFrames"], 700)
        self.assertTrue(out["asleepAfterStop"])
        self.assertTrue(out["meterAtRest"])
        self.assertEqual(out["hiddenQueued"], 0, "a hidden window draws nothing")
        self.assertEqual(out["visibleQueued"], 1)
        self.assertEqual(out["startScreenQueued"], 0, "behind the Start screen it stays asleep")
        self.assertEqual(out["leaveStartScreenQueued"], 1)
        self.assertEqual(out["heldFrames"], 300)
        self.assertLessEqual(out["afterReleaseFrames"], 10)
        self.assertEqual(out["dirtyQueued"], 1)
        self.assertTrue(out["dirtyStillReads"])

    def test_old_always_on_loop_is_gone(self):
        js = (DAW / "js" / "transport.js").read_text(encoding="utf-8")
        start = js.index("function frame(now)")
        body = js[start:js.index("\n  }\n", start)]
        self.assertNotIn("mainRafId = requestAnimationFrame(frame);\n    const dt", body,
                         "the frame must not re-arm itself before deciding whether anything can move")
        self.assertIn("frameBusy()", body)


MASTER_ANALYZER_JS = DAW / "js" / "master_analyzer.js"
CPU_METER_JS = DAW / "js" / "cpu_meter.js"


class AnalyzerAndCpuMeterSleep(unittest.TestCase):
    """The Master Analyzer re-woke on every silent meter frame (the engine streams them all the time) and ran behind
    the Start screen; the CPU meter polled every 1.5 s for ever, with no engine and behind a hidden window."""

    def test_master_analyzer_ignores_silent_meter_frames_and_the_start_screen(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        script = r"""
var subs = {}, rafQ = new Map(), rafSeq = 0, docL = {};
global.window = global;
global.requestAnimationFrame = function (fn) { rafSeq++; rafQ.set(rafSeq, fn); return rafSeq; };
global.cancelAnimationFrame = function (id) { rafQ.delete(id); };
global.addEventListener = function () {};
global.getComputedStyle = function () { return { getPropertyValue: function () { return ''; } }; };
var mk = function () { return { hidden: false, style: {}, dataset: {}, children: [], classList: { toggle: function () {}, add: function () {} },
  appendChild: function (c) { this.children.push(c); return c; }, append: function () {}, setAttribute: function () {}, addEventListener: function () {},
  getContext: function () { return new Proxy({}, { get: function () { return function () {}; } }); }, clientWidth: 0, clientHeight: 0,
  getBoundingClientRect: function () { return { width: 0, height: 0 }; } }; };
global.document = { readyState: 'complete', hidden: false, documentElement: { dataset: {} }, body: mk(),
  createElement: mk, createElementNS: mk, createTextNode: function (t) { return { nodeType: 3, textContent: t }; },
  getElementById: function () { return null; }, addEventListener: function (ev, f) { (docL[ev] = docL[ev] || []).push(f); } };
global.HX = { S: { session: { master: { id: 'm' } } }, T: { playing: false }, mcp: { connected: true },
  on: function (ev, f) { (subs[ev] = subs[ev] || []).push(f); }, emit: function (ev, d) { (subs[ev] || []).forEach(function (f) { f(d); }); },
  h: function () { return mk(); } };
require(process.argv[2]);
var stepAll = function () { var q = Array.from(rafQ.values()); rafQ.clear(); q.forEach(function (f) { f(); }); };
var r = {};
HX.masterAnalyzer.open();
for (var i = 0; i < 20; i++) stepAll();
r.asleepAfterOpen = rafQ.size;
HX.emit('meter-frame', { rolling: false });
r.silentQueued = rafQ.size;
HX.S.session.master._loud = { m: -14, s: -15 };
HX.emit('meter-frame', { rolling: false });
r.loudQueued = rafQ.size;
for (var j = 0; j < 5; j++) stepAll();
HX.mode = 'noengine';
stepAll(); r.startScreenQueued = rafQ.size;
HX.emit('meter-frame', { rolling: true }); r.startScreenWake = rafQ.size;
HX.mode = 'engine'; HX.emit('mode', 'engine'); r.leaveStartScreen = rafQ.size;
HX.S.session = null; HX.allTracks = function () { return null; };   // no session, no track list: no crash
stepAll(); r.noSessionOk = true;
console.log(JSON.stringify(r));
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(script, encoding="utf-8")
            res = subprocess.run([node, str(f), str(MASTER_ANALYZER_JS)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        self.assertEqual(res.returncode, 0, res.stdout[-1500:] + res.stderr[-1500:])
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["asleepAfterOpen"], 0, "open, stopped and silent: the drawer settles and stops")
        self.assertEqual(out["silentQueued"], 0, "a silent meter frame must not wake it")
        self.assertEqual(out["loudQueued"], 1)
        self.assertEqual(out["startScreenQueued"], 0)
        self.assertEqual(out["startScreenWake"], 0)
        self.assertEqual(out["leaveStartScreen"], 1)
        self.assertTrue(out["noSessionOk"])

    def test_cpu_meter_polls_only_connected_and_visible(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        script = r"""
var subs = {}, docL = {}, timers = new Map(), seq = 0, frameCb = null;
global.window = global;
global.setInterval = function (fn) { seq++; timers.set(seq, fn); return seq; };
global.clearInterval = function (id) { timers.delete(id); };
var mk = function () { return { hidden: false, textContent: '', title: '', style: {}, dataset: {}, classList: { toggle: function () {} },
  setAttribute: function () {}, addEventListener: function () {} }; };
var els = { '#cpuMeter': mk(), '#cpuBar': mk(), '#cpuPct': mk(), '#cpuDisk': mk() };
global.document = { readyState: 'complete', hidden: false, addEventListener: function (ev, f) { (docL[ev] = docL[ev] || []).push(f); } };
global.HX = { $: function (q) { return els[q] || null; }, mcp: { connected: false }, T: { playing: false }, mode: 'noengine',
  on: function (ev, f) { (subs[ev] = subs[ev] || []).push(f); }, emit: function (ev, d) { (subs[ev] || []).forEach(function (f) { f(d); }); },
  onFrame: function (f) { frameCb = f; } };
require(process.argv[2]);
var r = {};
r.timersAtBoot = timers.size;                                 // no engine: no poll
HX.mcp.connected = true; HX.mode = 'engine'; HX.emit('live'); HX.emit('mode', 'engine');
r.timersConnected = timers.size;
document.hidden = true; (docL.visibilitychange || []).forEach(function (f) { f(); });
r.timersHidden = timers.size;
document.hidden = false; (docL.visibilitychange || []).forEach(function (f) { f(); });
r.timersVisible = timers.size;
HX.mode = 'noengine'; HX.emit('mode', 'noengine');
r.timersStartScreen = timers.size;
HX.mode = 'engine'; HX.emit('mode', 'engine');
HX.mcp.connected = false; HX.emit('live');
r.timersDisconnected = timers.size;
HX.emit('meter-frame', null); HX.emit('meter-frame', { dspLoad: null, xruns: null });   // empty engine stats: no crash
HX.HXcpu = HX.cpuMeter.ingest(null);
HX.mode = 'demo';
frameCb(0, 0.016, 1000);
var w1 = els['#cpuBar'].style.width;
els['#cpuBar'].style.width = 'untouched';
frameCb(0, 0.016, 2000);                                      // stopped demo: steady idle value, no DOM rewrite
r.demoIdle = HX.cpuMeter.state().pct; r.firstWidth = w1; r.rewritten = els['#cpuBar'].style.width !== 'untouched';
console.log(JSON.stringify(r));
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(script, encoding="utf-8")
            res = subprocess.run([node, str(f), str(CPU_METER_JS)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        self.assertEqual(res.returncode, 0, res.stdout[-1500:] + res.stderr[-1500:])
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertEqual(out["timersAtBoot"], 0)
        self.assertEqual(out["timersConnected"], 1, "connected: exactly one poll timer, however often it is asked")
        self.assertEqual(out["timersHidden"], 0)
        self.assertEqual(out["timersVisible"], 1)
        self.assertEqual(out["timersStartScreen"], 0)
        self.assertEqual(out["timersDisconnected"], 0)
        self.assertEqual(out["demoIdle"], 3)
        self.assertEqual(out["firstWidth"], "3%")
        self.assertFalse(out["rewritten"])


MODULAR_AUDIO_JS = DAW / "js" / "modular_audio.js"


class ReverbImpulseDebounce(unittest.TestCase):
    """Every Size / Decay move rebuilt the whole reverb impulse synchronously, so dragging the knob stuttered on older
    Intel Macs. During a drag the rebuild now waits for the knob to rest; code calls and letting go still build at once."""

    def test_drag_coalesces_rebuilds_and_code_calls_stay_immediate(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        script = r"""
var docL = {}, timers = new Map(), seq = 0, clock = 0;
global.window = global;
global.performance = { now: function () { return clock; } };
global.setTimeout = function (fn, ms) { seq++; timers.set(seq, { fn: fn, at: clock + ms }); return seq; };
global.clearTimeout = function (id) { timers.delete(id); };
global.document = { addEventListener: function (ev, f) { (docL[ev] = docL[ev] || []).push(f); } };
global.HX = { on: function () {}, off: function () {}, emit: function () {} };
var param = function () { return { value: 0, setValueAtTime: function (v) { this.value = v; }, setTargetAtTime: function (v) { this.value = v; },
  linearRampToValueAtTime: function () {}, exponentialRampToValueAtTime: function () {}, cancelScheduledValues: function () {}, cancelAndHoldAtTime: function () {} }; };
var node = function (kind) { return new Proxy({ kind: kind, connect: function (d) { return d; }, disconnect: function () {}, start: function () {}, stop: function () {},
  getByteFrequencyData: function () {}, getByteTimeDomainData: function () {}, getFloatTimeDomainData: function () {}, getFloatFrequencyData: function () {}, fftSize: 2048, frequencyBinCount: 1024 },
  { get: function (t, k) { if (k in t || typeof k !== 'string' || k === 'then') return t[k]; t[k] = param(); return t[k]; } }); };
var convs = [];
var buffer = function (ch, len, sr) { var d = []; for (var i = 0; i < ch; i++) d.push(new Float32Array(len)); return { length: len, sampleRate: sr, getChannelData: function (c) { return d[c]; } }; };
global.AudioContext = function () {
  var base = { sampleRate: 48000, currentTime: 0, state: 'running', destination: node('Destination'), resume: function () { return Promise.resolve(); },
    close: function () { return Promise.resolve(); }, createBuffer: buffer, createPeriodicWave: function () { return {}; }, addEventListener: function () {} };
  return new Proxy(base, { get: function (t, k) { if (k in t) return t[k]; if (typeof k === 'string' && k.indexOf('create') === 0) return function () { var n = node(k.slice(6)); if (k === 'createConvolver') convs.push(n); return n; }; return undefined; } });
};
require(process.argv[2]);
var a = HX.modularAudio;
a.init(); a.startAudio();
var conv = convs[0], r = {};
r.firstBuilt = !!conv.buffer;
var s0 = a.reverbIrStats().builds;
a.setParam('reverb', 'decay', 3); r.codeCallImmediate = conv.buffer.length;     // a call from code: at once
a.setParam('reverb', 'decay', 3); r.sameSkipped = a.reverbIrStats().builds - s0; // same settings: not built again
(docL.pointerdown || []).forEach(function (f) { f({}); });
var before = a.reverbIrStats().builds, lenBefore = conv.buffer.length;
for (var i = 0; i < 30; i++) { clock += 16; a.setParam('reverb', 'decay', 1 + i * 0.1); }  // a 30-move drag
r.buildsDuringDrag = a.reverbIrStats().builds - before;
r.lenDuringDrag = conv.buffer.length === lenBefore;
r.pending = a.reverbIrStats().pending;
clock += 60; timers.forEach(function (t, id) { if (t.at <= clock) { timers.delete(id); t.fn(); } });
r.buildsAfterRest = a.reverbIrStats().builds - before;
r.lenAfterRest = conv.buffer.length;
a.setParam('reverb', 'size', 2.5);
r.pendingBeforeRelease = a.reverbIrStats().pending;
(docL.pointerup || []).forEach(function (f) { f({}); });
r.pendingAfterRelease = a.reverbIrStats().pending;
r.buildsAfterRelease = a.reverbIrStats().builds - before;
a.setParam('reverb', 'mix', 0.5); r.mixNoRebuild = a.reverbIrStats().builds - before;
console.log(JSON.stringify(r));
process.exit(0);
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(script, encoding="utf-8")
            res = subprocess.run([node, str(f), str(MODULAR_AUDIO_JS)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        self.assertEqual(res.returncode, 0, res.stdout[-1500:] + res.stderr[-1500:])
        out = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertTrue(out["firstBuilt"], "the first build is never deferred")
        self.assertEqual(out["codeCallImmediate"], round(48000 * 3 / 0.84))
        self.assertEqual(out["sameSkipped"], 1, "the same settings are built once")
        self.assertEqual(out["buildsDuringDrag"], 0, "no rebuild while the knob moves")
        self.assertTrue(out["lenDuringDrag"])
        self.assertTrue(out["pending"])
        self.assertEqual(out["buildsAfterRest"], 1, "one rebuild once the knob rests")
        self.assertEqual(out["lenAfterRest"], round(48000 * 3.9 / 0.84))
        self.assertTrue(out["pendingBeforeRelease"])
        self.assertFalse(out["pendingAfterRelease"], "letting go builds at once")
        self.assertEqual(out["buildsAfterRelease"], 2)
        self.assertEqual(out["mixNoRebuild"], 2, "Mix never rebuilds the impulse")


if __name__ == "__main__":
    unittest.main()
