"""Tests for HypnoMix Studio Arrangement Time Editing (⌘I, ⇧⌘D, ⇧⌘⌫/Delete, ⇧⌘X, ⇧⌘V)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)
JS_DIR = ROOT / "js"


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    if proc.returncode != 0:
        raise AssertionError(f"node exited {proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return json.loads(proc.stdout)


_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

const JS_DIR = __JS_DIR__;

function makeEl(tag) {
  const el = {
    nodeType: 1,
    tagName: String(tag || 'div').toUpperCase(),
    id: '',
    hidden: false,
    disabled: false,
    tabIndex: 0,
    textContent: '',
    isContentEditable: false,
    dataset: {},
    style: {},
    attrs: {},
    children: [],
    parentNode: null,
    _listeners: {},
    classList: { _set: new Set(), add(...cs) { cs.forEach((c) => this._set.add(c)); }, remove(...cs) { cs.forEach((c) => this._set.delete(c)); }, toggle(c, f) { if (f) this._set.add(c); else this._set.delete(c); return !!f; }, contains(c) { return this._set.has(c); } },
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'id') this.id = String(v); },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    append(...nodes) {
      for (const n of nodes) {
        if (n == null || n === false) continue;
        const c = (n && n.nodeType) ? n : { nodeType: 3, textContent: String(n), parentNode: this };
        c.parentNode = this;
        this.children.push(c);
      }
    },
    remove() {
      if (this.parentNode && this.parentNode.children) {
        const i = this.parentNode.children.indexOf(this);
        if (i >= 0) this.parentNode.children.splice(i, 1);
      }
      this.parentNode = null;
    },
    contains(t) {
      if (t === this) return true;
      for (const c of this.children) if (c && c.contains && c.contains(t)) return true;
      return false;
    },
    addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
    dispatch(ev, e) {
      e = Object.assign({ type: ev, target: this, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() {} }, e || {});
      for (const fn of (this._listeners[ev] || []).slice()) fn(e);
      if (ev === 'click' && typeof this.onclick === 'function') this.onclick(e);
      return e;
    },
    focus() { document.activeElement = this; },
    getBoundingClientRect() { return { left: 100, top: 40, bottom: 64, right: 160, width: 60, height: 24 }; },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of (n.children || [])) {
          if (c.nodeType === 1) {
            if (sel === 'button' && c.tagName === 'BUTTON') out.push(c);
            else if (sel.startsWith('#') && c.id === sel.slice(1)) out.push(c);
            else if (sel.startsWith('[data-time-op=') && c.attrs['data-time-op'] === sel.slice(14, -1)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    },
  };
  return el;
}

const body = makeEl('body');
const docListeners = {};
global.document = {
  body,
  activeElement: body,
  documentElement: { dataset: { theme: 'dark' } },
  createElement: (tag) => makeEl(tag),
  createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
  querySelector: (sel) => body.querySelector(sel),
  querySelectorAll: (sel) => body.querySelectorAll(sel),
  addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
  dispatchEvent(ev, e) {
    e = Object.assign({ type: ev, target: body, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() {} }, e || {});
    for (const fn of (docListeners[ev] || []).slice()) fn(e);
    return e;
  },
};
global.window = global;
global.location = { protocol: 'http:', port: '4820', hostname: '127.0.0.1', href: 'http://127.0.0.1:4820/daw/' };
global.innerWidth = 1280;
global.localStorage = { _d: {}, getItem(k) { return this._d[k] ?? null; }, setItem(k, v) { this._d[k] = String(v); } };
global.matchMedia = () => ({ matches: false });
global.requestAnimationFrame = () => 1;
global.cancelAnimationFrame = () => {};

function load(name) {
  const src = fs.readFileSync(path.join(JS_DIR, name), 'utf8');
  vm.runInThisContext(src, { filename: name });
}

load('util.js');
load('timemap.js');
load('mock.js');
load('mcp.js');
load('store.js');
load('time_ops.js');

const toasts = [];
HX.toast = (msg) => toasts.push(msg);
HX.modalOpen = () => false;
HX.arrange = { dirty: false };
HX.pos = () => 0;

function resetSession() {
  const S = HX.S;
  S.history = [];
  S.future = [];
  S.ui.view = 'arrange';
  S.ui.clipId = null;
  S.session = { bpm: 120, sr: 48000, returns: [], lengthBeats: 32, loop: { on: true, start: 4, end: 8 }, tracks: [], master: null };
  S.session.tracks = [
    {
      id: 't1', name: 'Drums', kind: 'audio', clips: [
        { id: 'c1', name: 'Beat', start: 0, len: 6, offs: 0, fadeIn: 0, fadeOut: 0 },
        { id: 'c2', name: 'Fill', start: 10, len: 4, offs: 0, fadeIn: 0, fadeOut: 0 },
      ],
    },
    {
      id: 't2', name: 'Synth', kind: 'midi', clips: [
        { id: 'm1', name: 'Pad', start: 2, len: 10, offs: 0, notes: [{ s: 0, d: 4, p: 60, v: 100 }, { s: 4, d: 4, p: 64, v: 100 }] },
      ],
    },
  ];
  S.session.master = { id: 'master', name: 'Master', isMaster: true, clips: [{ id: 'mc', start: 0, len: 16 }] };
  HX.timeOps.clipboard = null;
  toasts.length = 0;
}

const snap = () => HX.S.session.tracks.map((t) => ({
  id: t.id,
  clips: t.clips.map((c) => ({ start: c.start, len: c.len, offs: c.offs || 0 })),
}));

(async () => {
__BODY__
})().catch((e) => { console.error(e); process.exit(1); });
"""


def _exec(body: str) -> dict:
    script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))).replace("__BODY__", body)
    return _run_node(script)


class TestDawTimeOps(unittest.TestCase):
    def test_index_and_arrange_wire_time_ops(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="js/time_ops.js"></script>', html)
        arrange = (JS_DIR / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("#timeBtn", arrange)
        self.assertIn("HX.timeOps.openMenu", arrange)

    def test_insert_silence_and_undo_redo(self):
        res = _exec(r"""
resetSession();
const before = snap();
const ok = HX.timeOps.insertSilence();
const after = snap();
const histLen = HX.S.history.length;
await HX.undo();
const undone = snap();
await HX.redo();
const redone = snap();
console.log(JSON.stringify({ ok, before, after, histLen, undone, redone }));
""")
        self.assertTrue(res["ok"])
        self.assertEqual(res["histLen"], 1)
        # t1: c1 [0,6] split at 4 -> [0,4] and [8,10]; c2 [10,14] -> [14,18]
        self.assertEqual(res["after"][0]["clips"], [
            {"start": 0, "len": 4, "offs": 0},
            {"start": 8, "len": 2, "offs": 4},
            {"start": 14, "len": 4, "offs": 0},
        ])
        # t2: m1 [2,12] split at 4 -> [2,4] and [8,16]
        self.assertEqual(res["after"][1]["clips"], [
            {"start": 2, "len": 2, "offs": 0},
            {"start": 8, "len": 8, "offs": 2},
        ])
        self.assertEqual(res["undone"], res["before"])
        self.assertEqual(res["redone"], res["after"])

    def test_duplicate_time_and_undo(self):
        res = _exec(r"""
resetSession();
const before = snap();
const ok = HX.timeOps.duplicateTime();
const after = snap();
await HX.undo();
const undone = snap();
console.log(JSON.stringify({ ok, before, after, undone }));
""")
        self.assertTrue(res["ok"])
        # t1: [4,8] has c1 slice [4,6] (len 2, offs 4) -> duplicated at [8,10]; c2 [10,14] -> [14,18]
        self.assertEqual(res["after"][0]["clips"], [
            {"start": 0, "len": 6, "offs": 0},
            {"start": 8, "len": 2, "offs": 4},
            {"start": 14, "len": 4, "offs": 0},
        ])
        # t2: m1 [2,12] split at 8 -> [2,8] + dup [8,12] (offs 2) + right [12,16] (offs 6)
        self.assertEqual(res["after"][1]["clips"], [
            {"start": 2, "len": 6, "offs": 0},
            {"start": 8, "len": 4, "offs": 2},
            {"start": 12, "len": 4, "offs": 6},
        ])
        self.assertEqual(res["undone"], res["before"])

    def test_delete_time_and_undo(self):
        res = _exec(r"""
resetSession();
const before = snap();
const ok = HX.timeOps.deleteTime();
const after = snap();
await HX.undo();
const undone = snap();
console.log(JSON.stringify({ ok, before, after, undone }));
""")
        self.assertTrue(res["ok"])
        # t1: c1 [0,6] trimmed to [0,4]; c2 [10,14] shifted left by 4 -> [6,10]
        self.assertEqual(res["after"][0]["clips"], [
            {"start": 0, "len": 4, "offs": 0},
            {"start": 6, "len": 4, "offs": 0},
        ])
        # t2: m1 [2,12] -> [2,4] + [4,8] (offs 6)
        self.assertEqual(res["after"][1]["clips"], [
            {"start": 2, "len": 2, "offs": 0},
            {"start": 4, "len": 4, "offs": 6},
        ])
        self.assertEqual(res["undone"], res["before"])

    def test_cut_time_and_paste_time(self):
        res = _exec(r"""
resetSession();
const cutOk = HX.timeOps.cutTime();
const afterCut = snap();
HX.S.session.loop.on = false;
HX.pos = () => 0;
const pasteOk = HX.timeOps.pasteTime();
const afterPaste = snap();
await HX.undo();
const afterUndoPaste = snap();
console.log(JSON.stringify({ cutOk, pasteOk, afterCut, afterPaste, afterUndoPaste }));
""")
        self.assertTrue(res["cutOk"])
        self.assertTrue(res["pasteOk"])
        # After pasting the 4-beat slice at beat 0:
        # t1: pasted [0,2] (offs 4), then shifted [4,8] and [10,14]
        self.assertEqual(res["afterPaste"][0]["clips"], [
            {"start": 0, "len": 2, "offs": 4},
            {"start": 4, "len": 4, "offs": 0},
            {"start": 10, "len": 4, "offs": 0},
        ])
        self.assertEqual(res["afterUndoPaste"], res["afterCut"])

    def test_clip_span_fallback_and_shortcuts(self):
        res = _exec(r"""
resetSession();
HX.S.session.loop.on = false;
const noRange = HX.timeOps.insertSilence();
HX.S.ui.clipId = 'c2'; // [10, 14]
document.dispatchEvent('keydown', { key: 'i', metaKey: true, shiftKey: false, altKey: false });
const afterKey = snap();
console.log(JSON.stringify({ noRange, toastCount: toasts.length, afterKey }));
""")
        self.assertFalse(res["noRange"])
        self.assertEqual(res["toastCount"], 1)
        # c2 [10,14] shifted to [14,18] by inserting 4 beats of silence at 10
        self.assertEqual(res["afterKey"][0]["clips"][1], {"start": 14, "len": 4, "offs": 0})

    def test_menu_renders_five_commands(self):
        res = _exec(r"""
resetSession();
HX.timeOps.openMenu();
const items = document.querySelectorAll('button').map((b) => b.attrs['data-time-op']);
HX.timeOps.closeMenu();
const afterClose = document.querySelectorAll('button').length;
console.log(JSON.stringify({ items, afterClose }));
""")
        self.assertEqual(res["items"], ["insertSilence", "duplicateTime", "deleteTime", "cutTime", "pasteTime"])
        self.assertEqual(res["afterClose"], 0)


_LIVE_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

const JS_DIR = __JS_DIR__;
function makeEl(tag) {
  const el = {
    nodeType: 1,
    tagName: String(tag || 'div').toUpperCase(),
    id: '', hidden: false, disabled: false, tabIndex: 0, textContent: '', isContentEditable: false,
    dataset: {}, style: {}, attrs: {}, children: [], parentNode: null, _listeners: {},
    classList: { _set: new Set(), add(...cs) { cs.forEach((c) => this._set.add(c)); }, remove() {}, toggle() { return false; }, contains() { return false; } },
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'id') this.id = String(v); },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    append(...nodes) { for (const n of nodes) if (n) this.children.push(n); },
    remove() {},
    contains(t) { return t === this; },
    addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
    focus() {},
    getBoundingClientRect() { return { left: 100, top: 40, bottom: 64, right: 160, width: 60, height: 24 }; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  return el;
}
const body = makeEl('body');
global.document = {
  body, activeElement: body, documentElement: { dataset: { theme: 'dark' } },
  createElement: (tag) => makeEl(tag), createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
  querySelector: () => null, querySelectorAll: () => [], addEventListener() {},
};
global.window = global;
global.location = { protocol: 'http:', port: '4820', hostname: '127.0.0.1', href: 'http://127.0.0.1:4820/daw/' };
global.innerWidth = 1280;
global.localStorage = { _d: {}, getItem(k) { return this._d[k] ?? null; }, setItem(k, v) { this._d[k] = String(v); } };
global.matchMedia = () => ({ matches: false });
global.requestAnimationFrame = () => 1;
global.cancelAnimationFrame = () => {};
global.performance = { now: () => Date.now() };
function load(name) {
  vm.runInThisContext(fs.readFileSync(path.join(JS_DIR, name), 'utf8'), { filename: name });
}
load('util.js');
load('timemap.js');
load('mock.js');
load('mcp.js');
load('store.js');
load('regions.js');
load('time_ops.js');

const toasts = [];
HX.toast = (msg) => toasts.push(msg);
HX.modalOpen = () => false;
HX.arrange = { dirty: false };
HX.pos = () => 0;

function makeLiveEngine(initRegs) {
  const spb = 24000;
  let seq = 100;
  let regs = initRegs.map((r) => Object.assign({ sourceOffset: 0, muted: false }, r));
  let undoStack = [];
  let redoStack = [];
  const snapRegs = () => regs.map((r) => Object.assign({}, r));
  const pushStep = (name) => { undoStack.push({ n: name, s: snapRegs() }); redoStack = []; };

  HX.mcp.connected = true;
  HX.mcp.tools = [
    'region_remove', 'region_split', 'region_move_to_sample',
    'region_copy_to_sample', 'region_resize_samples', 'region_mute',
    'region_get_info', 'track_get_regions', 'session_undo', 'session_redo',
  ];
  HX.mcp.has = (t) => HX.mcp.tools.includes(t);
  HX.mcp.trackRegions = async (tid) => ({
    regions: regs.filter((r) => r.trackId === tid).map((r) => Object.assign({}, r)),
  });
  HX.mcp.call = async (tool, args) => {
    if (tool === 'region_get_info') {
      const r = regs.find((x) => x.regionId === (args.regionId || args.region_id));
      return r ? { gainDb: 0, fadeInSamples: 64, fadeOutSamples: 64, muted: !!r.muted } : { gainDb: 0 };
    }
    if (tool === 'region_get_peaks') return { peaks: [0, 0] };
    if (tool === 'region_remove') {
      const id = args.region_id || args.regionId;
      const i = regs.findIndex((x) => x.regionId === id);
      if (i < 0) throw new Error('region not found: ' + id);
      pushStep('remove region');
      regs.splice(i, 1);
      return { undoStep: 'remove region' };
    }
    if (tool === 'region_copy_to_sample') {
      const srcId = args.regionId || args.region_id;
      const s = regs.find((x) => x.regionId === srcId);
      if (!s) throw new Error('region not found: ' + srcId);
      pushStep('copy region');
      const newId = 'r_' + (++seq);
      regs.push(Object.assign({}, s, {
        regionId: newId,
        trackId: args.trackId || s.trackId,
        startSample: args.sample,
      }));
      return { regionId: newId, undoStep: 'copy region' };
    }
    if (tool === 'region_move_to_sample') {
      const id = args.regionId || args.region_id;
      const r = regs.find((x) => x.regionId === id);
      if (!r) throw new Error('region not found: ' + id);
      pushStep('move region');
      r.startSample = args.sample;
      return { regionId: r.regionId, undoStep: 'move region' };
    }
    if (tool === 'region_resize_samples') {
      const id = args.regionId || args.region_id;
      const r = regs.find((x) => x.regionId === id);
      if (!r) throw new Error('region not found: ' + id);
      const newLen = args.endSample - args.startSample;
      if (newLen <= 0 || args.startSample < r.startSample || args.endSample > r.startSample + r.lengthSamples) {
        throw new Error('resize out of bounds: ' + id);
      }
      pushStep('resize region');
      const deltaStart = args.startSample - r.startSample;
      r.sourceOffset += deltaStart;
      r.startSample = args.startSample;
      r.lengthSamples = newLen;
      return { regionId: r.regionId, undoStep: 'resize region' };
    }
    if (tool === 'region_split') {
      const id = args.regionId || args.region_id;
      const r = regs.find((x) => x.regionId === id);
      if (!r) throw new Error('region not found: ' + id);
      const at = args.sample;
      if (at <= r.startSample || at >= r.startSample + r.lengthSamples) throw new Error('split outside region');
      pushStep('split region');
      const origEnd = r.startSample + r.lengthSamples;
      const leftLen = at - r.startSample;
      const rightId = 'r_' + (++seq);
      const right = Object.assign({}, r, {
        regionId: rightId,
        startSample: at,
        lengthSamples: origEnd - at,
        sourceOffset: r.sourceOffset + leftLen,
      });
      r.lengthSamples = leftLen;
      regs.push(right);
      return { leftRegionId: r.regionId, rightRegionId: rightId, undoStep: 'split region' };
    }
    if (tool === 'region_mute') {
      const id = args.region_id || args.regionId;
      const r = regs.find((x) => x.regionId === id);
      if (!r) throw new Error('region not found: ' + id);
      const label = args.muted ? 'mute region' : 'unmute region';
      pushStep(label);
      r.muted = !!args.muted;
      return { muted: r.muted, undoStep: label };
    }
    if (tool === 'session_undo') {
      if (!undoStack.length) return { undoDepthBefore: 0, undoDepthAfter: 0 };
      const before = undoStack.length;
      const x = undoStack.pop();
      redoStack.push({ n: x.n, s: snapRegs() });
      regs = x.s;
      return { undoDepthBefore: before, undoDepthAfter: undoStack.length, nextRedo: x.n };
    }
    if (tool === 'session_redo') {
      if (!redoStack.length) return { redoDepthBefore: 0, redoDepthAfter: 0 };
      const before = redoStack.length;
      const x = redoStack.pop();
      undoStack.push({ n: x.n, s: snapRegs() });
      regs = x.s;
      return { redoDepthBefore: before, redoDepthAfter: redoStack.length, nextUndo: x.n };
    }
    return {};
  };
  return {
    spb,
    getRegs: () => regs.slice().sort((a, b) => a.startSample - b.startSample).map((r) => ({
      id: r.regionId,
      start: r.startSample / spb,
      len: r.lengthSamples / spb,
      srcOff: r.sourceOffset / spb,
      muted: !!r.muted,
      source: r.sourceName,
    })),
    uiClips: (tid) => HX.track(tid).clips.slice().sort((a, b) => a.start - b.start).map((c) => ({
      id: c.id, start: c.start, len: c.len, muted: !!c.muted,
    })),
  };
}

(async () => {
__BODY__
})().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
"""


def _exec_live(body: str) -> dict:
    script = _LIVE_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))).replace("__BODY__", body)
    return _run_node(script)


class TestDawTimeOpsLiveEngine(unittest.TestCase):
    def test_r_b3_3_live_cut_then_paste_and_double_undo_redo_full_clips(self):
        res = _exec_live(r"""
const spb = 24000;
const eng = makeLiveEngine([
  { regionId: 'r1', trackId: 't1', name: 'Beat', type: 'audio', sourceName: 'beat.wav', startSample: 4 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
  { regionId: 'r2', trackId: 't1', name: 'Fill', type: 'audio', sourceName: 'fill.wav', startSample: 12 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
]);
HX.S.session = {
  name: 'LiveDemo', tempo: 120, sampleRate: 48000, lengthBeats: 32,
  tracks: [{
    id: 't1', name: 'Drums', kind: 'audio', real: true,
    clips: [
      { id: 'r1', name: 'Beat', kind: 'audio', real: true, source: 'beat.wav', start: 4, len: 4, pos: 4 * spb, lenS: 4 * spb },
      { id: 'r2', name: 'Fill', kind: 'audio', real: true, source: 'fill.wav', start: 12, len: 4, pos: 12 * spb, lenS: 4 * spb },
    ],
  }],
  returns: [], master: { id: 'm', isMaster: true, clips: [] },
};
const orig = eng.getRegs();
HX.timeOps.cutTime({ start: 4, end: 8 });
await new Promise((r) => setTimeout(r, 40));
const uiAfterCut = eng.uiClips('t1');
const lenBeatsAfterCut = HX.S.session.lengthBeats;

HX.timeOps.pasteTime(12);
await new Promise((r) => setTimeout(r, 40));
const opToasts = toasts.slice();
const afterPasteRegs = eng.getRegs();
const afterPasteUi = eng.uiClips('t1');

await HX.undo(); // Undo Paste Time
const afterUndoPasteRegs = eng.getRegs();
const afterUndoPasteUi = eng.uiClips('t1');

await HX.undo(); // Undo Cut Time
const afterUndoCutRegs = eng.getRegs();
const afterUndoCutUi = eng.uiClips('t1');

await HX.redo(); // Redo Cut Time
const afterRedoCutUi = eng.uiClips('t1');

await HX.redo(); // Redo Paste Time
const afterRedoPasteRegs = eng.getRegs();
const afterRedoPasteUi = eng.uiClips('t1');
const badToasts = toasts.filter((m) => !/^(Undo|Redo): /.test(m));

console.log(JSON.stringify({
  orig, opToasts, badToasts, uiAfterCut, lenBeatsAfterCut,
  afterPasteRegs, afterPasteUi,
  afterUndoPasteRegs, afterUndoPasteUi,
  afterUndoCutRegs, afterUndoCutUi,
  afterRedoCutUi,
  afterRedoPasteRegs, afterRedoPasteUi,
}));
""")
        self.assertEqual(res["opToasts"], [])
        self.assertEqual(res["badToasts"], [])
        self.assertEqual(res["lenBeatsAfterCut"], 32)
        self.assertEqual(len(res["uiAfterCut"]), 1)
        self.assertEqual(res["uiAfterCut"][0]["start"], 8)
        self.assertEqual(len(res["afterPasteRegs"]), 2)
        self.assertEqual(
            [(r["start"], r["len"], r["srcOff"], r["muted"], r["source"]) for r in res["afterPasteRegs"]],
            [(8, 4, 0, False, "fill.wav"), (12, 4, 0, False, "beat.wav")],
        )
        self.assertEqual(len(res["afterPasteUi"]), 2)
        self.assertEqual(len(res["afterUndoPasteUi"]), 1)
        self.assertEqual(res["afterUndoPasteUi"][0]["start"], 8)
        self.assertEqual(res["afterUndoCutRegs"], res["orig"])
        self.assertEqual([(c["id"], c["start"], c["len"]) for c in res["afterUndoCutUi"]], [("r1", 4, 4), ("r2", 12, 4)])
        self.assertEqual(len(res["afterRedoCutUi"]), 1)
        self.assertEqual(
            [(r["start"], r["len"], r["srcOff"], r["muted"], r["source"]) for r in res["afterRedoPasteRegs"]],
            [(8, 4, 0, False, "fill.wav"), (12, 4, 0, False, "beat.wav")],
        )
        self.assertEqual(len(res["afterRedoPasteUi"]), 2)

    def test_r_b3_3_live_cut_then_paste_spanning_clip_and_double_paste(self):
        res = _exec_live(r"""
const spb = 24000;
const eng = makeLiveEngine([
  { regionId: 'r_span', trackId: 't1', name: 'LongLoop', type: 'audio', sourceName: 'long.wav', startSample: 0, lengthSamples: 12 * spb, sourceOffset: 0 },
]);
HX.S.session = {
  name: 'SpanDemo', tempo: 120, sampleRate: 48000, lengthBeats: 32,
  tracks: [{
    id: 't1', name: 'Vox', kind: 'audio', real: true,
    clips: [
      { id: 'r_span', name: 'LongLoop', kind: 'audio', real: true, source: 'long.wav', start: 0, len: 12, pos: 0, lenS: 12 * spb },
    ],
  }],
  returns: [], master: { id: 'm', isMaster: true, clips: [] },
};
const orig = eng.getRegs();
HX.timeOps.cutTime({ start: 4, end: 8 });
await new Promise((r) => setTimeout(r, 40));
const uiAfterCut = eng.uiClips('t1');

// First Paste Time at beat 4 restores the middle [4, 8] slice (srcOff=4, len=4)
HX.timeOps.pasteTime(4);
await new Promise((r) => setTimeout(r, 40));
const afterFirstPaste = eng.getRegs();
const afterFirstPasteUi = eng.uiClips('t1');

// Second Paste Time from same cut clipboard at beat 16
HX.timeOps.pasteTime(16);
await new Promise((r) => setTimeout(r, 40));
const opToasts = toasts.slice();
const afterSecondPaste = eng.getRegs();

// Undo all 3 steps back to the exact original single 12-beat region
await HX.undo();
await HX.undo();
await HX.undo();
const badToasts = toasts.filter((m) => !/^(Undo|Redo): /.test(m));
const afterUndoAllRegs = eng.getRegs();
const afterUndoAllUi = eng.uiClips('t1');

console.log(JSON.stringify({
  orig, opToasts, badToasts, uiAfterCut, afterFirstPaste, afterFirstPasteUi, afterSecondPaste, afterUndoAllRegs, afterUndoAllUi,
}));
""")
        self.assertEqual(res["opToasts"], [])
        self.assertEqual(res["badToasts"], [])
        self.assertEqual([(c["start"], c["len"]) for c in res["uiAfterCut"]], [(0, 4), (4, 4)])
        self.assertEqual(
            [(r["start"], r["len"], r["srcOff"], r["muted"]) for r in res["afterFirstPaste"]],
            [(0, 4, 0, False), (4, 4, 4, False), (8, 4, 8, False)],
        )
        self.assertEqual(len(res["afterFirstPasteUi"]), 3)
        self.assertEqual(
            [(r["start"], r["len"], r["srcOff"], r["muted"]) for r in res["afterSecondPaste"]],
            [(0, 4, 0, False), (4, 4, 4, False), (8, 4, 8, False), (16, 4, 4, False)],
        )
        self.assertEqual(res["afterUndoAllRegs"], res["orig"])
        self.assertEqual([(c["start"], c["len"]) for c in res["afterUndoAllUi"]], [(0, 12)])


if __name__ == "__main__":
    unittest.main()
