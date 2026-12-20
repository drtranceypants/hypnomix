"""Tests for Feature Worker 5:
1. Moving per-note MPE expression lanes (Bend, Slide CC74, Pressure) with moved notes in pianoroll.js (+ Undo/Redo).
2. 1-Click MIDI Track Freeze / Unfreeze in mixer.js (Engine mode + Demo mode + track_remove fallback).
3. Real engine wiring for Mixer A/B Crossfader in mixer.js (equal-power fader RPCs, coalescing, nominal restore).
"""
import json
import math
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(25),
    )
    if res.returncode != 0:
        raise AssertionError(
            f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return json.loads(res.stdout.strip().splitlines()[-1])


PR_HARNESS = r"""
const fs = require('fs');
const path = require('path');

const activeElRef = { current: null };
const docListeners = {};
const evBus = {};
const toasts = [];
const logs = [];

function makeEl(tag) {
  const el = {
    tagName: (tag || 'DIV').toUpperCase(),
    style: {},
    dataset: {},
    children: [],
    textContent: '',
    value: '',
    hidden: false,
    isConnected: true,
    isContentEditable: false,
    clientWidth: 400,
    clientHeight: 160,
    _listeners: {},
    classList: {
      _s: new Set(),
      add(...cs) { cs.filter(Boolean).forEach((c) => this._s.add(c)); },
      remove(...cs) { cs.forEach((c) => this._s.delete(c)); },
      toggle(c, f) { const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; },
      contains(c) { return this._s.has(c); },
    },
    setAttribute(k, v) { this[k] = String(v); },
    getAttribute(k) { return this[k]; },
    addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
    removeEventListener(ev, fn) { this._listeners[ev] = (this._listeners[ev] || []).filter((f) => f !== fn); },
    dispatchEvent(ev) { (this._listeners[ev.type] || []).forEach((fn) => fn(ev)); },
    append(...kids) { kids.forEach((k) => { if (k && typeof k === 'object') this.children.push(k); }); },
    insertBefore(k, ref) {
      if (!k || typeof k !== 'object') return;
      const i = ref ? this.children.indexOf(ref) : -1;
      if (i >= 0) this.children.splice(i, 0, k); else this.children.push(k);
    },
    contains(other) { return other === this || this.children.some((c) => c && c.contains && c.contains(other)); },
    focus() { activeElRef.current = this; this.dispatchEvent({ type: 'focusin', target: this }); },
    getBoundingClientRect() { return { left: 0, top: 0, width: this.clientWidth, height: this.clientHeight }; },
    setPointerCapture() {},
    querySelectorAll() { return []; },
    querySelector() { return null; },
    getContext() {
      return {
        fillStyle: '', strokeStyle: '', lineWidth: 1, globalAlpha: 1, font: '',
        textAlign: '', textBaseline: '',
        save() {}, restore() {}, setLineDash() {},
        fillRect() {}, strokeRect() {}, fillText() {}, clearRect() {},
        setTransform() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
      };
    },
  };
  return el;
}

global.window = global;
global.location = { protocol: 'http:', port: '8000' };
global.performance = { now: () => Date.now() };
global.requestAnimationFrame = (fn) => fn();
global.localStorage = { getItem: () => null, setItem() {} };
global.document = {
  documentElement: { dataset: { theme: 'dark' } },
  get activeElement() { return activeElRef.current; },
  addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
  removeEventListener() {},
  dispatchEvent(ev) { (docListeners[ev.type] || []).forEach((fn) => fn(ev)); },
};

global.HX = {
  on(ev, fn) { (evBus[ev] = evBus[ev] || []).push(fn); },
  emit(ev, data) { (evBus[ev] || []).slice().forEach((fn) => fn(data)); },
  onFrame() {},
  log(src, msg) { logs.push([src, msg]); },
  toast(msg) { toasts.push(msg); },
  hash(s) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return h; },
  rng() { return () => 0.5; },
  css() { return '#888'; },
  fitCanvas(cv) { return cv.getContext('2d'); },
  clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); },
  dbToGain(db) { return Math.pow(10, db / 20); },
  modalOpen: () => false,
  noEngineScreen: () => false,
  arrange: { dirty: false },
  h(sel, attrs, ...kids) {
    const tag = String(sel || 'div').split(/[.#]/)[0] || 'div';
    const el = makeEl(tag);
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        if (k.startsWith('on') && typeof attrs[k] === 'function') el.addEventListener(k.slice(2), attrs[k]);
        else el[k] = attrs[k];
      });
    }
    kids.forEach((k) => { if (typeof k === 'string') el.textContent += k; else if (k) el.children.push(k); });
    return el;
  },
};

const rootDir = %s;
eval(fs.readFileSync(path.join(rootDir, 'mcp.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'mock.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'store.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'regions.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'pr_mpe_multi.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'pianoroll.js'), 'utf8'));
"""


MIXER_HARNESS = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = %s;

class ClassList {
  constructor() { this._s = new Set(); }
  add(...cs) { cs.filter(Boolean).forEach((c) => this._s.add(c)); }
  remove(...cs) { cs.forEach((c) => this._s.delete(c)); }
  toggle(c, f) { const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; }
  contains(c) { return this._s.has(c); }
}

class El {
  constructor(tag) {
    this.nodeType = 1;
    this.tagName = String(tag || 'div').toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.attributes = {};
    this.dataset = {};
    this.style = { setProperty() {}, removeProperty() {}, getPropertyValue() { return ''; } };
    this.classList = new ClassList();
    this.listeners = {};
    this._text = '';
    this.hidden = false;
    this.disabled = false;
    this.value = '';
    this.scrollLeft = 0;
    this.scrollTop = 0;
    this.clientWidth = 800;
    this.clientHeight = 600;
    this.offsetHeight = 60;
  }
  set id(v) { this._id = v; this.attributes.id = v; }
  get id() { return this._id || ''; }
  set className(v) { this.classList = new ClassList(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => this.classList.add(c)); }
  get className() { return [...this.classList._s].join(' '); }
  set textContent(v) { this._text = String(v == null ? '' : v); this.children = []; }
  get textContent() { return this._text + this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set innerHTML(v) { this._text = String(v || ''); this.children = []; }
  get firstChild() { return this.children[0] || null; }
  append(...nodes) {
    for (const n of nodes) {
      if (n == null || n === false) continue;
      if (typeof n === 'string') this._text += n;
      else { n.parentNode = this; this.children.push(n); }
    }
  }
  insertBefore(n, ref) {
    if (!n) return;
    n.parentNode = this;
    const i = ref ? this.children.indexOf(ref) : -1;
    if (i >= 0) this.children.splice(i, 0, n); else this.children.push(n);
  }
  remove() {
    if (this.parentNode) {
      const i = this.parentNode.children.indexOf(this);
      if (i >= 0) this.parentNode.children.splice(i, 1);
      this.parentNode = null;
    }
  }
  setAttribute(k, v) { this.attributes[k] = String(v); if (k === 'id') this._id = String(v); }
  getAttribute(k) { return this.attributes[k] !== undefined ? this.attributes[k] : null; }
  addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }
  removeEventListener(ev, fn) { this.listeners[ev] = (this.listeners[ev] || []).filter((f) => f !== fn); }
  contains(n) { for (let x = n; x; x = x.parentNode) if (x === this) return true; return false; }
  closest() { return null; }
  getBoundingClientRect() { return { left: 0, top: 0, right: 100, bottom: 40, width: 100, height: 40 }; }
  _matches(sel) {
    return sel.split(',').some((part) => {
      const s = part.trim();
      if (!s) return false;
      if (s.startsWith('#')) return this.id === s.slice(1);
      if (s.startsWith('.')) return this.classList.contains(s.slice(1));
      return this.tagName.toLowerCase() === s.toLowerCase();
    });
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (node) => {
      for (const c of node.children) {
        if (c && typeof c === 'object') {
          if (c._matches(sel)) out.push(c);
          walk(c);
        }
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  click() {
    const ev = { target: this, stopPropagation() {}, preventDefault() {} };
    if (typeof this.onclick === 'function') this.onclick(ev);
    (this.listeners.click || []).forEach((fn) => fn(ev));
  }
}

const body = new El('body');
const viewMixer = new El('section'); viewMixer.id = 'viewMixer';
body.append(viewMixer);

const document = {
  body,
  activeElement: null,
  createElement: (t) => new El(t),
  createTextNode: (t) => String(t),
  addEventListener() {},
  removeEventListener() {},
  querySelector: (s) => body.querySelector(s),
  querySelectorAll: (s) => body.querySelectorAll(s),
};

const ctx = {
  window: null,
  document,
  location: { protocol: 'http:', port: '8000' },
  performance: { now: () => Date.now() },
  innerWidth: 1200,
  setTimeout,
  clearTimeout,
  addEventListener() {},
  removeEventListener() {},
  Float32Array,
  Date, Math, JSON, Object, Array, Set, Map, WeakMap, Promise, Error, RegExp, String, Number, Boolean, isFinite, parseFloat, parseInt,
  console,
};
ctx.window = ctx;
vm.createContext(ctx);

for (const name of ['util.js', 'mcp.js', 'mock.js', 'store.js']) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'js', name), 'utf8'), ctx, { filename: name });
}

const HX = ctx.HX;
const toasts = [];
const logs = [];
const touched = [];
HX.watchVisible = () => {};
HX.unwatchVisible = () => {};
HX.isVisible = () => true;
HX.onFrame = () => {};
HX.toast = (m) => { toasts.push(String(m)); };
HX.log = (src, m) => { logs.push([src, m]); };
HX.modalOpen = () => false;
HX.arrange = { dirty: false };
HX.liveEngine = {
  PALETTE: ['#e05a54', '#56a6cf', '#8cbe68'],
  ref: () => null,
  send: () => undefined,
  touch: (id) => { touched.push(id); },
  afterChange: () => {},
  quiet: async () => ({}),
};

vm.runInContext(fs.readFileSync(path.join(ROOT, 'js', 'mixer.js'), 'utf8'), ctx, { filename: 'mixer.js' });
"""


class TestPianoRollMpeMove(unittest.TestCase):
    def test_move_selected_shifts_bend_slide_pressure_and_undo_redo(self):
        script = (PR_HARNESS % json.dumps(str(ROOT / "js"))) + r"""
(async () => {
  /* Stateful mock MIDI + CC + Undo engine */
  let notesState = [
    { noteId: 'n1', note: 60, velocity: 96, channel: 3, startRegionBeats: 0.5, lengthBeats: 1.0 },
    { noteId: 'n2', note: 64, velocity: 88, channel: 4, startRegionBeats: 4.0, lengthBeats: 1.0 },
  ];
  let ccState = [
    { channel: 3, kind: 'bend', points: [{ beat: 0.5, value: 0 }, { beat: 1.0, value: 2048 }, { beat: 1.5, value: -4096 }] },
    { channel: 3, kind: 'cc', controller: 74, points: [{ beat: 0.75, value: 96 }, { beat: 1.25, value: 32 }] },
    { channel: 3, kind: 'pressure', points: [{ beat: 1.0, value: 110 }] },
    { channel: 4, kind: 'bend', points: [{ beat: 4.5, value: 1024 }] },
  ];
  const undoStack = [];
  const redoStack = [];
  const calls = [];
  const snap = () => ({ notes: JSON.parse(JSON.stringify(notesState)), cc: JSON.parse(JSON.stringify(ccState)) });
  const pushUndo = (name) => { undoStack.push({ name, before: snap() }); redoStack.length = 0; };

  HX.mcp.connected = true;
  HX.mcp.tools = [
    'midi_note_list', 'midi_note_edit', 'midi_note_import_json_into_region',
    'midi_cc_list', 'midi_cc_write', 'track_get_mpe', 'session_undo', 'session_redo', 'track_get_regions',
  ];
  HX.mcp.call = async (tool, args) => {
    calls.push({ tool, args: JSON.parse(JSON.stringify(args || {})) });
    if (tool === 'track_get_mpe') {
      return { trackId: 't1', on: true, zone: 'lower', members: 15, globalChannel: 1, memberChannels: [2, 3, 4, 5], member_bend_range: 48 };
    }
    if (tool === 'track_get_regions') {
      return { regions: [{ regionId: 'r1', name: 'Lead', type: 'midi', startSample: 0, lengthSamples: 48000 * 8 }] };
    }
    if (tool === 'midi_note_list') {
      return { regionId: args.regionId, notes: JSON.parse(JSON.stringify(notesState)) };
    }
    if (tool === 'midi_cc_list') {
      return { regionId: args.region_id, count: ccState.length, lists: JSON.parse(JSON.stringify(ccState)) };
    }
    if (tool === 'midi_note_edit') {
      pushUndo('edit midi notes');
      for (const ed of (args.edits || [])) {
        const n = notesState.find((x) => String(x.noteId) === String(ed.noteId));
        if (!n) continue;
        if (ed.startBeats != null) n.startRegionBeats = ed.startBeats;
        if (ed.lengthBeats != null) n.lengthBeats = ed.lengthBeats;
        if (ed.note != null) n.note = ed.note;
        if (ed.velocity != null) n.velocity = ed.velocity;
      }
      return { ok: true };
    }
    if (tool === 'midi_cc_write') {
      pushUndo('edit midi controller');
      const key = (l) => l.channel + '/' + l.kind + '/' + (l.controller == null ? '' : l.controller);
      let l = ccState.find((x) => key(x) === key(args));
      if (!l) { l = { channel: args.channel, kind: args.kind, controller: args.controller, points: [] }; ccState.push(l); }
      l.points = l.points
        .filter((p) => p.beat < args.start_beats - 1e-9 || p.beat > args.end_beats + 1e-9)
        .concat(args.points || [])
        .sort((a, b) => a.beat - b.beat);
      return { regionId: args.region_id, written: (args.points || []).length };
    }
    if (tool === 'session_undo') {
      const beforeDepth = undoStack.length;
      if (!beforeDepth) return { undoDepthBefore: 0, undoDepthAfter: 0, nextRedo: '' };
      const step = undoStack.pop();
      redoStack.push({ name: step.name, after: snap() });
      notesState = JSON.parse(JSON.stringify(step.before.notes));
      ccState = JSON.parse(JSON.stringify(step.before.cc));
      return { undoDepthBefore: beforeDepth, undoDepthAfter: undoStack.length, nextRedo: step.name };
    }
    if (tool === 'session_redo') {
      const beforeDepth = redoStack.length;
      if (!beforeDepth) return { redoDepthBefore: 0, redoDepthAfter: 0, nextUndo: '' };
      const step = redoStack.pop();
      undoStack.push({ name: step.name, before: snap() });
      notesState = JSON.parse(JSON.stringify(step.after.notes));
      ccState = JSON.parse(JSON.stringify(step.after.cc));
      return { redoDepthBefore: beforeDepth, redoDepthAfter: redoStack.length, nextUndo: step.name };
    }
    return {};
  };

  HX.S.session = {
    name: 'MpeMoveTest', tempo: 120, sig: [4, 4], sampleRate: 48000, lengthBeats: 32,
    tracks: [], returns: [], master: null,
  };
  const track = { id: 't1', name: 'Synth', kind: 'midi', color: '#56a6cf', real: true, clips: [], devices: [], sends: [] };
  const clip = HX.regionToClip({ regionId: 'r1', name: 'Lead', type: 'midi', startSample: 0, lengthSamples: 48000 * 8 }, 48000, 120, 'MpeMoveTest');
  track.clips.push(clip);
  HX.S.session.tracks.push(track);
  HX.S.ui.trackId = 't1';
  HX.S.ui.clipId = 'r1';

  await HX.loadClipNotes(clip);
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  await new Promise((r) => setTimeout(r, 15));

  const beforeN1 = JSON.parse(JSON.stringify(clip.notes.find((n) => n.noteId === 'n1')));

  /* Move n1 horizontally by +2.0 beats (from [0.5, 1.5] -> [2.5, 3.5]) */
  HX.pianoRoll.state.selected = new Set(['n1']);
  calls.length = 0;
  await HX.pianoRoll.moveSelected(2.0, 0, { metaKey: true });

  const ccWritesAfterMove = calls.filter((c) => c.tool === 'midi_cc_write').map((c) => c.args);
  const ccAfterMove = JSON.parse(JSON.stringify(ccState));
  const histLen = HX.S.history.length;
  const histOps = HX.S.history[0] ? HX.S.history[0].ops.map((o) => o.param) : [];
  const afterN1 = JSON.parse(JSON.stringify(clip.notes.find((n) => n.noteId === 'n1')));
  const afterN2 = JSON.parse(JSON.stringify(clip.notes.find((n) => n.noteId === 'n2')));

  /* Undo restores note AND MPE curves to [0.5, 1.5] */
  await HX.undo();
  const afterUndoN1 = JSON.parse(JSON.stringify(clip.notes.find((n) => n.noteId === 'n1')));
  const ccAfterUndo = JSON.parse(JSON.stringify(ccState));

  /* Redo re-applies moved note AND shifted MPE curves to [2.5, 3.5] */
  await HX.redo();
  const afterRedoN1 = JSON.parse(JSON.stringify(clip.notes.find((n) => n.noteId === 'n1')));
  const ccAfterRedo = JSON.parse(JSON.stringify(ccState));

  console.log(JSON.stringify({
    beforeN1,
    ccWritesAfterMove,
    ccAfterMove,
    histLen,
    histOps,
    afterN1,
    afterN2,
    afterUndoN1,
    ccAfterUndo,
    afterRedoN1,
    ccAfterRedo,
  }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["histLen"], 1)
        self.assertEqual(r["histOps"][0], "midiNotes")
        self.assertGreaterEqual(r["histOps"].count("midiExpr"), 6)

        # After move: note at 2.5, MPE points shifted by +2.0, old span [0.5, 1.5] empty
        self.assertAlmostEqual(r["afterN1"]["t"], 2.5, places=4)
        self.assertEqual(r["afterN1"]["mpe"]["bend"], [{"t": 0, "v": 0}, {"t": 0.5, "v": 12}, {"t": 1, "v": -24}])
        self.assertEqual(r["afterN1"]["mpe"]["slide"], [{"t": 0.25, "v": 96}, {"t": 0.75, "v": 32}])
        self.assertEqual(r["afterN1"]["mpe"]["pressure"], [{"t": 0.5, "v": 110}])

        by_lane = {(l["channel"], l["kind"], l.get("controller")): l["points"] for l in r["ccAfterMove"]}
        self.assertEqual(by_lane[(3, "bend", None)], [{"beat": 2.5, "value": 0}, {"beat": 3.0, "value": 2048}, {"beat": 3.5, "value": -4096}])
        self.assertEqual(by_lane[(3, "cc", 74)], [{"beat": 2.75, "value": 96}, {"beat": 3.25, "value": 32}])
        self.assertEqual(by_lane[(3, "pressure", None)], [{"beat": 3.0, "value": 110}])
        # Unmoved note n2 on ch 4 untouched
        self.assertEqual(by_lane[(4, "bend", None)], [{"beat": 4.5, "value": 1024}])
        self.assertEqual(r["afterN2"]["mpe"]["bend"], [{"t": 0.5, "v": 6}])

        # After Undo: restored to [0.5, 1.5]
        self.assertAlmostEqual(r["afterUndoN1"]["t"], 0.5, places=4)
        self.assertEqual(r["afterUndoN1"]["mpe"]["bend"], [{"t": 0, "v": 0}, {"t": 0.5, "v": 12}, {"t": 1, "v": -24}])
        self.assertEqual(r["afterUndoN1"]["mpe"]["slide"], [{"t": 0.25, "v": 96}, {"t": 0.75, "v": 32}])
        self.assertEqual(r["afterUndoN1"]["mpe"]["pressure"], [{"t": 0.5, "v": 110}])
        undo_lane = {(l["channel"], l["kind"], l.get("controller")): l["points"] for l in r["ccAfterUndo"]}
        self.assertEqual(undo_lane[(3, "bend", None)], [{"beat": 0.5, "value": 0}, {"beat": 1.0, "value": 2048}, {"beat": 1.5, "value": -4096}])
        self.assertEqual(undo_lane[(3, "cc", 74)], [{"beat": 0.75, "value": 96}, {"beat": 1.25, "value": 32}])
        self.assertEqual(undo_lane[(3, "pressure", None)], [{"beat": 1.0, "value": 110}])

        # After Redo: back at [2.5, 3.5]
        self.assertAlmostEqual(r["afterRedoN1"]["t"], 2.5, places=4)
        redo_lane = {(l["channel"], l["kind"], l.get("controller")): l["points"] for l in r["ccAfterRedo"]}
        self.assertEqual(redo_lane[(3, "bend", None)], [{"beat": 2.5, "value": 0}, {"beat": 3.0, "value": 2048}, {"beat": 3.5, "value": -4096}])
        self.assertEqual(redo_lane[(3, "cc", 74)], [{"beat": 2.75, "value": 96}, {"beat": 3.25, "value": 32}])
        self.assertEqual(redo_lane[(3, "pressure", None)], [{"beat": 3.0, "value": 110}])

    def test_overlapping_clamp_zero_pointer_drag_and_demo_undo(self):
        script = (PR_HARNESS % json.dumps(str(ROOT / "js"))) + r"""
(async () => {
  let notesState = [
    { noteId: 'n1', note: 60, velocity: 96, channel: 2, startRegionBeats: 0.5, lengthBeats: 1.0 },
  ];
  let ccState = [
    { channel: 2, kind: 'bend', points: [{ beat: 0.5, value: 0 }, { beat: 1.0, value: 4096 }, { beat: 1.5, value: 2048 }] },
    { channel: 2, kind: 'cc', controller: 74, points: [{ beat: 1.0, value: 100 }] },
  ];
  const calls = [];

  HX.mcp.connected = true;
  HX.mcp.tools = [
    'midi_note_list', 'midi_note_edit', 'midi_cc_list', 'midi_cc_write', 'track_get_mpe', 'track_get_regions',
  ];
  HX.mcp.call = async (tool, args) => {
    calls.push({ tool, args: JSON.parse(JSON.stringify(args || {})) });
    if (tool === 'track_get_mpe') return { trackId: 't1', on: true, zone: 'lower', members: 15, globalChannel: 1, memberChannels: [2, 3], member_bend_range: 48 };
    if (tool === 'track_get_regions') return { regions: [{ regionId: 'r1', name: 'Lead', type: 'midi', startSample: 0, lengthSamples: 48000 * 8 }] };
    if (tool === 'midi_note_list') return { regionId: args.regionId, notes: JSON.parse(JSON.stringify(notesState)) };
    if (tool === 'midi_cc_list') return { regionId: args.region_id, count: ccState.length, lists: JSON.parse(JSON.stringify(ccState)) };
    if (tool === 'midi_note_edit') {
      for (const ed of (args.edits || [])) {
        const n = notesState.find((x) => String(x.noteId) === String(ed.noteId));
        if (n && ed.startBeats != null) n.startRegionBeats = ed.startBeats;
      }
      return { ok: true };
    }
    if (tool === 'midi_cc_write') {
      const key = (l) => l.channel + '/' + l.kind + '/' + (l.controller == null ? '' : l.controller);
      let l = ccState.find((x) => key(x) === key(args));
      if (!l) { l = { channel: args.channel, kind: args.kind, controller: args.controller, points: [] }; ccState.push(l); }
      l.points = l.points
        .filter((p) => p.beat < args.start_beats - 1e-9 || p.beat > args.end_beats + 1e-9)
        .concat(args.points || [])
        .sort((a, b) => a.beat - b.beat);
      return { regionId: args.region_id, written: (args.points || []).length };
    }
    return {};
  };

  HX.S.session = {
    name: 'OverlapTest', tempo: 120, sig: [4, 4], sampleRate: 48000, lengthBeats: 32,
    tracks: [], returns: [], master: null,
  };
  const track = { id: 't1', name: 'Lead', kind: 'midi', color: '#56a6cf', real: true, clips: [], devices: [], sends: [] };
  const clip = HX.regionToClip({ regionId: 'r1', name: 'Lead', type: 'midi', startSample: 0, lengthSamples: 48000 * 8 }, 48000, 120, 'OverlapTest');
  track.clips.push(clip);
  HX.S.session.tracks.push(track);
  HX.S.ui.trackId = 't1';
  HX.S.ui.clipId = 'r1';

  await HX.loadClipNotes(clip);
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  await new Promise((r) => setTimeout(r, 15));

  /* 1. Move by -2.0 beats (clamped to 0 -> actualDt = -0.5, overlaps old [0.5, 1.5]) */
  HX.pianoRoll.state.selected = new Set(['n1']);
  calls.length = 0;
  await HX.pianoRoll.moveSelected(-2.0, 0, { metaKey: true });
  const ccAfterClampZero = JSON.parse(JSON.stringify(ccState));
  const n1AfterClampZero = JSON.parse(JSON.stringify(clip.notes[0]));

  /* 2. Pointer drag-move by +1.0 beat on gridCv */
  calls.length = 0;
  const cv = HX.pianoRoll.state.gridCv;
  const st = HX.pianoRoll.state;
  const y60 = (127 - 60) * 12 - st.scrollY + 4;
  const x0 = 0 * st.zoom + 10;
  cv.dispatchEvent({ type: 'pointerdown', button: 0, clientX: x0, clientY: y60, pointerId: 1 });
  cv.dispatchEvent({ type: 'pointermove', clientX: x0 + st.zoom, clientY: y60, metaKey: true });
  cv.dispatchEvent({ type: 'pointerup', clientX: x0 + st.zoom, clientY: y60 });
  await HX.historyIdle();
  const ccAfterDrag = JSON.parse(JSON.stringify(ccState));
  const dragCcWrites = calls.filter((c) => c.tool === 'midi_cc_write').length;
  const n1AfterDrag = JSON.parse(JSON.stringify(clip.notes[0]));

  /* 3. Demo mode (offline): moveSelected + Undo + Redo preserves MPE */
  HX.mcp.connected = false;
  clip.real = false;
  HX.S.history = []; HX.S.future = [];
  clip.notes = [{
    noteId: 'd1', t: 1.0, len: 1.0, pitch: 60, vel: 100, channel: 2,
    mpe: { bend: [{ t: 0.5, v: 12 }], slide: [{ t: 0.25, v: 80 }], pressure: [{ t: 0.75, v: 64 }] },
  }];
  HX.pianoRoll.state.selected = new Set(['d1']);
  await HX.pianoRoll.moveSelected(1.5, 0, { metaKey: true });
  const demoAfterMove = JSON.parse(JSON.stringify(clip.notes[0]));
  await HX.undo();
  const demoAfterUndo = JSON.parse(JSON.stringify(clip.notes[0]));
  await HX.redo();
  const demoAfterRedo = JSON.parse(JSON.stringify(clip.notes[0]));

  console.log(JSON.stringify({
    ccAfterClampZero,
    n1AfterClampZero,
    ccAfterDrag,
    dragCcWrites,
    n1AfterDrag,
    demoAfterMove,
    demoAfterUndo,
    demoAfterRedo,
  }));
})();
"""
        r = _run_node(script)
        clamp_lane = {(l["channel"], l["kind"], l.get("controller")): l["points"] for l in r["ccAfterClampZero"]}
        self.assertAlmostEqual(r["n1AfterClampZero"]["t"], 0.0, places=4)
        self.assertEqual(clamp_lane[(2, "bend", None)], [{"beat": 0, "value": 0}, {"beat": 0.5, "value": 4096}, {"beat": 1, "value": 2048}])
        self.assertEqual(clamp_lane[(2, "cc", 74)], [{"beat": 0.5, "value": 100}])

        drag_lane = {(l["channel"], l["kind"], l.get("controller")): l["points"] for l in r["ccAfterDrag"]}
        self.assertGreaterEqual(r["dragCcWrites"], 4)
        self.assertAlmostEqual(r["n1AfterDrag"]["t"], 1.0, places=4)
        self.assertEqual(drag_lane[(2, "bend", None)], [{"beat": 1, "value": 0}, {"beat": 1.5, "value": 4096}, {"beat": 2, "value": 2048}])
        self.assertEqual(drag_lane[(2, "cc", 74)], [{"beat": 1.5, "value": 100}])

        self.assertAlmostEqual(r["demoAfterMove"]["t"], 2.5, places=4)
        self.assertEqual(r["demoAfterMove"]["mpe"]["bend"], [{"t": 0.5, "v": 12}])
        self.assertAlmostEqual(r["demoAfterUndo"]["t"], 1.0, places=4)
        self.assertEqual(r["demoAfterUndo"]["mpe"]["slide"], [{"t": 0.25, "v": 80}])
        self.assertAlmostEqual(r["demoAfterRedo"]["t"], 2.5, places=4)
        self.assertEqual(r["demoAfterRedo"]["mpe"]["pressure"], [{"t": 0.75, "v": 64}])


class TestMidiTrackFreezeUnfreeze(unittest.TestCase):
    def test_midi_freeze_unfreeze_engine_mode(self):
        script = (MIXER_HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  const calls = [];
  HX.mcp.connected = true;
  HX.mcp.tools = ['track_bounce', 'tracks_add', 'session_import_audio', 'track_set_mute', 'plugin_set_enabled', 'track_remove', 'track_freeze', 'track_unfreeze'];
  HX.mcp.has = (name) => HX.mcp.tools.includes(name);
  HX.mcp.call = async (tool, args) => {
    calls.push({ tool, args: JSON.parse(JSON.stringify(args || {})) });
    if (tool === 'track_bounce') return { ok: true, path: args.path };
    if (tool === 'tracks_add') return { ok: true, trackId: 'frz_audio_1' };
    if (tool === 'session_import_audio') return { ok: true, trackIds: ['frz_audio_1'] };
    return { ok: true };
  };

  HX.S.session = {
    name: 'FreezeSong', tempo: 120, sampleRate: 48000, lengthBeats: 32, dir: '/sessions/FreezeSong',
    crossfader: 0,
    tracks: [
      {
        id: 'm1', name: 'Synth Lead', kind: 'midi', color: '#56a6cf', real: true,
        faderDb: -3, pan: 0, mute: false, solo: false, arm: false, frozen: false,
        clips: [{ id: 'mc1', name: 'Melody', kind: 'midi', start: 0, len: 8, notes: [] }],
        sends: [],
        devices: [
          { id: 'p0:Synth', name: 'Poly Synth', kind: 'plugin', on: true, real: true, index: 0, params: [] },
          { id: 'p1:Chorus', name: 'Chorus', kind: 'plugin', on: false, real: true, index: 1, params: [] },
          { id: 'p2:Verb', name: 'Hall Reverb', kind: 'plugin', on: true, real: true, index: 2, params: [] },
        ],
        meter: { l: -60, r: -60, pk: -60 },
      },
      {
        id: 'a1', name: 'Drums', kind: 'audio', color: '#e05a54', real: true,
        faderDb: 0, pan: 0, mute: false, solo: false, arm: false, frozen: false,
        clips: [], sends: [], devices: [], meter: { l: -60, r: -60, pk: -60 },
      },
    ],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, color: '#888', faderDb: 0, pan: 0, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
  };
  HX.mountMixer();

  const m1 = HX.track('m1');
  await HX.toggleFreeze(m1);
  const freezeCalls = calls.slice();
  const trackOrderAfterFreeze = HX.S.session.tracks.map((t) => ({ id: t.id, name: t.name, kind: t.kind }));
  const frozenState = {
    frozen: !!m1.frozen,
    mute: !!m1.mute,
    devOn: m1.devices.map((d) => !!d.on),
    midiFreeze: JSON.parse(JSON.stringify(m1._midiFreeze || null)),
    toast: toasts[toasts.length - 1] || '',
  };

  /* Unfreeze */
  calls.length = 0;
  await HX.toggleFreeze(m1);
  const unfreezeCalls = calls.slice();
  const trackOrderAfterUnfreeze = HX.S.session.tracks.map((t) => ({ id: t.id, name: t.name, kind: t.kind }));
  const unfrozenState = {
    frozen: !!m1.frozen,
    mute: !!m1.mute,
    devOn: m1.devices.map((d) => !!d.on),
    midiFreeze: m1._midiFreeze || null,
    toast: toasts[toasts.length - 1] || '',
  };

  console.log(JSON.stringify({
    freezeCalls,
    trackOrderAfterFreeze,
    frozenState,
    unfreezeCalls,
    trackOrderAfterUnfreeze,
    unfrozenState,
  }));
})();
"""
        r = _run_node(script)
        f_tools = [c["tool"] for c in r["freezeCalls"]]
        self.assertIn("track_bounce", f_tools)
        self.assertIn("track_set_mute", f_tools)
        self.assertIn("plugin_set_enabled", f_tools)

        bounce_call = next(c for c in r["freezeCalls"] if c["tool"] == "track_bounce")
        self.assertEqual(bounce_call["args"]["track_id"], "m1")
        self.assertTrue(bounce_call["args"]["path"].startswith("/sessions/FreezeSong/export/"))

        # Frozen audio track inserted right after m1
        self.assertEqual([t["id"] for t in r["trackOrderAfterFreeze"]], ["m1", "frz_audio_1", "a1"])
        self.assertEqual(r["trackOrderAfterFreeze"][1]["name"], "Synth Lead (Frozen)")
        self.assertEqual(r["trackOrderAfterFreeze"][1]["kind"], "audio")

        fs = r["frozenState"]
        self.assertTrue(fs["frozen"])
        self.assertTrue(fs["mute"])
        self.assertEqual(fs["devOn"], [False, False, False])
        self.assertEqual(fs["midiFreeze"]["bounceTrackId"], "frz_audio_1")
        self.assertFalse(fs["midiFreeze"]["prevMute"])
        self.assertEqual(len(fs["midiFreeze"]["prevBypassed"]), 2)
        self.assertIn("Frozen MIDI track Synth Lead", fs["toast"])

        # Unfreeze removes bounce track, restores prevMute and only previously-active devices (0 and 2, NOT 1)
        u_tools = [c["tool"] for c in r["unfreezeCalls"]]
        self.assertIn("track_remove", u_tools)
        rm_call = next(c for c in r["unfreezeCalls"] if c["tool"] == "track_remove")
        self.assertEqual(rm_call["args"], {"track_id": "frz_audio_1", "confirm": True})
        self.assertEqual([t["id"] for t in r["trackOrderAfterUnfreeze"]], ["m1", "a1"])

        us = r["unfrozenState"]
        self.assertFalse(us["frozen"])
        self.assertFalse(us["mute"])
        self.assertEqual(us["devOn"], [True, False, True])
        self.assertIsNone(us["midiFreeze"])

    def test_midi_unfreeze_fallback_without_track_remove_and_demo_mode(self):
        script = (MIXER_HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  const calls = [];
  /* 1. Engine mode without track_remove: unfreeze mutes bounce track instead */
  HX.mcp.connected = true;
  HX.mcp.tools = ['track_bounce', 'tracks_add', 'session_import_audio', 'track_set_mute', 'plugin_set_enabled'];
  HX.mcp.has = (name) => HX.mcp.tools.includes(name);
  HX.mcp.call = async (tool, args) => {
    calls.push({ tool, args: JSON.parse(JSON.stringify(args || {})) });
    if (tool === 'track_bounce') return { ok: true, path: args.path };
    if (tool === 'tracks_add') return { ok: true, trackId: 'frz_b2' };
    return { ok: true };
  };

  HX.S.session = {
    name: 'FallbackSong', tempo: 120, sampleRate: 48000, lengthBeats: 16, dir: '/sessions/FallbackSong',
    crossfader: 0,
    tracks: [
      {
        id: 'm2', name: 'Pad', kind: 'midi', color: '#8cbe68', real: true,
        faderDb: 0, pan: 0, mute: true, solo: false, arm: false, frozen: false,
        clips: [{ id: 'mc2', name: 'Chords', kind: 'midi', start: 0, len: 4, notes: [] }],
        sends: [],
        devices: [{ id: 'p0:Pad', name: 'Pad Synth', kind: 'plugin', on: true, real: true, index: 0, params: [] }],
        meter: { l: -60, r: -60, pk: -60 },
      },
    ],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, color: '#888', faderDb: 0, pan: 0, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
  };
  HX.mountMixer();

  const m2 = HX.track('m2');
  await HX.toggleFreeze(m2);
  calls.length = 0;
  await HX.toggleFreeze(m2);
  const fallbackUnfreezeCalls = calls.slice();
  const fallbackState = {
    frozen: !!m2.frozen,
    muteRestoredTrue: !!m2.mute,
    devOn: m2.devices[0].on,
    bounceMuted: !!(HX.track('frz_b2') && HX.track('frz_b2').mute),
  };

  /* 2. Demo / offline mode freeze + unfreeze */
  HX.mcp.connected = false;
  const demoTrack = {
    id: 'dm1', name: 'Bass MIDI', kind: 'midi', color: '#56a6cf', real: false,
    faderDb: -2, pan: 0, mute: false, solo: false, arm: false, frozen: false,
    clips: [{ id: 'dc1', name: 'Line', kind: 'midi', start: 0, len: 4, notes: [] }],
    sends: [],
    devices: [{ id: 'd0', name: 'Sub', kind: 'plugin', on: true, real: false, index: 0, params: [] }],
    meter: { l: -60, r: -60, pk: -60 },
  };
  HX.S.session.tracks = [demoTrack];
  await HX.toggleFreeze(demoTrack);
  const demoFrozen = {
    frozen: !!demoTrack.frozen,
    mute: !!demoTrack.mute,
    devOn: !!demoTrack.devices[0].on,
    midiFreeze: JSON.parse(JSON.stringify(demoTrack._midiFreeze || null)),
  };
  await HX.toggleFreeze(demoTrack);
  const demoUnfrozen = {
    frozen: !!demoTrack.frozen,
    mute: !!demoTrack.mute,
    devOn: !!demoTrack.devices[0].on,
    midiFreeze: demoTrack._midiFreeze || null,
  };

  console.log(JSON.stringify({ fallbackUnfreezeCalls, fallbackState, demoFrozen, demoUnfrozen }));
})();
"""
        r = _run_node(script)
        mute_calls = [c["args"] for c in r["fallbackUnfreezeCalls"] if c["tool"] == "track_set_mute"]
        self.assertIn({"id": "frz_b2", "value": True}, mute_calls)
        self.assertIn({"id": "m2", "value": True}, mute_calls)
        self.assertFalse(r["fallbackState"]["frozen"])
        self.assertTrue(r["fallbackState"]["muteRestoredTrue"])
        self.assertTrue(r["fallbackState"]["devOn"])
        self.assertTrue(r["fallbackState"]["bounceMuted"])

        self.assertTrue(r["demoFrozen"]["frozen"])
        self.assertTrue(r["demoFrozen"]["mute"])
        self.assertFalse(r["demoFrozen"]["devOn"])
        self.assertTrue(r["demoFrozen"]["midiFreeze"]["demo"])
        self.assertFalse(r["demoFrozen"]["midiFreeze"]["prevMute"])

        self.assertFalse(r["demoUnfrozen"]["frozen"])
        self.assertFalse(r["demoUnfrozen"]["mute"])
        self.assertTrue(r["demoUnfrozen"]["devOn"])
        self.assertIsNone(r["demoUnfrozen"]["midiFreeze"])


class TestMixerCrossfaderEngineWiring(unittest.TestCase):
    def test_crossfader_equal_power_coalescing_and_nominal_restore(self):
        script = (MIXER_HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  const faderCalls = [];
  HX.mcp.connected = true;
  HX.mcp.tools = ['track_set_fader_db'];
  HX.mcp.has = (name) => HX.mcp.tools.includes(name);
  HX.mcp.call = async (tool, args) => {
    if (tool === 'track_set_fader_db' || tool === 'track_set_fader') {
      faderCalls.push({ tool, id: args.id, db: args.db });
    }
    return { ok: true, db: args && args.db };
  };

  HX.S.session = {
    name: 'XfadeSong', tempo: 120, sampleRate: 48000, lengthBeats: 32, crossfader: 0,
    tracks: [
      { id: 'tA', name: 'Deck A', kind: 'audio', color: '#e05a54', real: true, faderDb: -6, pan: 0, mute: false, solo: false, arm: false, crossfadeAssign: 'A', clips: [], sends: [], devices: [], meter: { l: -60, r: -60, pk: -60 } },
      { id: 'tB', name: 'Deck B', kind: 'audio', color: '#56a6cf', real: true, faderDb: -3, pan: 0, mute: false, solo: false, arm: false, crossfadeAssign: 'B', clips: [], sends: [], devices: [], meter: { l: -60, r: -60, pk: -60 } },
      { id: 'tU', name: 'Unassigned', kind: 'audio', color: '#8cbe68', real: true, faderDb: -2, pan: 0, mute: false, solo: false, arm: false, crossfadeAssign: null, clips: [], sends: [], devices: [], meter: { l: -60, r: -60, pk: -60 } },
    ],
    returns: [],
    master: { id: 'M', name: 'Master', isMaster: true, color: '#888', faderDb: 0, pan: 0, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
  };
  HX.mountMixer();

  /* 1. Full B (+1.0): tA attenuated to -60, tB stays nominal -3 (no redundant RPC), tU untouched */
  faderCalls.length = 0;
  await HX.applyCrossfaderToEngine(1.0);
  const fullBCalls = faderCalls.slice();

  /* 2. Coalesced burst of rapid updates: should NOT send 5x RPCs, final state matches -1.0 (full A) */
  faderCalls.length = 0;
  HX.applyCrossfaderToEngine(0.8);
  HX.applyCrossfaderToEngine(0.4);
  HX.applyCrossfaderToEngine(-0.2);
  HX.applyCrossfaderToEngine(-0.6);
  const burstP = HX.applyCrossfaderToEngine(-1.0);
  await burstP;
  const burstCalls = faderCalls.slice();

  /* 3. Mid-right (+0.5): equal-power law relative to each track's baseDb */
  faderCalls.length = 0;
  await HX.applyCrossfaderToEngine(0.5, { immediate: true });
  const halfBCalls = faderCalls.slice();

  /* 4. Center (0): restores exact nominal baseDb for both tA (-6) and tB (-3) */
  faderCalls.length = 0;
  await HX.applyCrossfaderToEngine(0, { immediate: true });
  const centerCalls = faderCalls.slice();

  /* 5. Unassign tA while crossfader is at +1.0 -> restores exact nominal -6 dB for tA */
  HX.S.session.crossfader = 1.0;
  await HX.applyCrossfaderToEngine(1.0, { immediate: true });
  faderCalls.length = 0;
  await HX.edit({ trackId: 'tA', param: 'crossfadeAssign' }, null, 'Unassign A');
  await new Promise((r) => setTimeout(r, 70));
  const unassignCalls = faderCalls.slice();

  /* 6. Moving tB's fader explicitly updates tB._xfadeBaseDb to -1 and reapplies */
  faderCalls.length = 0;
  await HX.edit({ trackId: 'tB', param: 'fader' }, -1, 'Deck B -1 dB');
  const baseDbAfterFaderMove = HX.track('tB')._xfadeBaseDb;
  faderCalls.length = 0;
  await HX.applyCrossfaderToEngine(-0.5, { immediate: true });
  const afterBaseUpdateCalls = faderCalls.slice();

  console.log(JSON.stringify({
    hasExport: typeof HX.applyCrossfaderToEngine === 'function',
    fullBCalls,
    burstCalls,
    halfBCalls,
    centerCalls,
    unassignCalls,
    baseDbAfterFaderMove,
    afterBaseUpdateCalls,
  }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["hasExport"])

        # 1. Full B (+1.0)
        self.assertEqual(len(r["fullBCalls"]), 1)
        self.assertEqual(r["fullBCalls"][0]["id"], "tA")
        self.assertEqual(r["fullBCalls"][0]["db"], -60)

        # 2. Rapid burst coalesced: <= 4 calls (at most 1 leading + 1 trailing for 2 tracks, far below 5*2=10)
        self.assertLessEqual(len(r["burstCalls"]), 4)
        last_by_id = {}
        for c in r["burstCalls"]:
            last_by_id[c["id"]] = c["db"]
        self.assertEqual(last_by_id.get("tA"), -6)
        self.assertEqual(last_by_id.get("tB"), -60)
        self.assertNotIn("tU", last_by_id)

        # 3. Half B (+0.5): equal-power math
        half_by_id = {c["id"]: c["db"] for c in r["halfBCalls"]}
        exp_a = round(-6 + 20 * math.log10(math.cos(0.75 * math.pi / 2)), 2)
        exp_b = round(-3 + 20 * math.log10(math.sin(0.75 * math.pi / 2)), 2)
        self.assertAlmostEqual(half_by_id["tA"], exp_a, places=2)
        self.assertAlmostEqual(half_by_id["tB"], exp_b, places=2)

        # 4. Center (0): exact nominal baseDb restored
        center_by_id = {c["id"]: c["db"] for c in r["centerCalls"]}
        self.assertEqual(center_by_id.get("tA"), -6)
        self.assertEqual(center_by_id.get("tB"), -3)

        # 5. Unassign tA while at +1.0 -> tA restored to exact -6
        unassign_by_id = {c["id"]: c["db"] for c in r["unassignCalls"]}
        self.assertEqual(unassign_by_id.get("tA"), -6)

        # 6. Explicit fader move updates _xfadeBaseDb -> -1, and -0.5 applies equal-power relative to -1
        self.assertEqual(r["baseDbAfterFaderMove"], -1)
        upd_by_id = {c["id"]: c["db"] for c in r["afterBaseUpdateCalls"]}
        exp_b_neg_half = round(-1 + 20 * math.log10(math.sin(0.25 * math.pi / 2)), 2)
        self.assertAlmostEqual(upd_by_id["tB"], exp_b_neg_half, places=2)


if __name__ == "__main__":
    unittest.main()
