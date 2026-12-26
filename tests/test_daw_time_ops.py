"""Tests for HypnoDAW Arrangement Time Editing (⌘I, ⇧⌘D, ⇧⌘⌫/Delete, ⇧⌘X, ⇧⌘V)."""
import json
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw as DW
from hypnomix.app import daw_scenes, dawreview
from hypnomix.project import ardour, export_project, stem_import
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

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
        timeout=_timeouts.scaled(15),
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
        self.assertEqual(res["items"], ["insertSilence", "duplicateTime", "deleteTime", "cutTime", "pasteTime", "consolidateToScene"])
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
    id: '', hidden: false, disabled: false, checked: false, tabIndex: 0, value: '', textContent: '', isContentEditable: false,
    dataset: {}, style: {}, attrs: {}, children: [], parentNode: null, _listeners: {},
    classList: {
      _set: new Set(),
      add(...cs) { cs.forEach((c) => this._set.add(c)); },
      remove(...cs) { cs.forEach((c) => this._set.delete(c)); },
      toggle(c, f) {
        if (f === undefined) { if (this._set.has(c)) { this._set.delete(c); return false; } this._set.add(c); return true; }
        if (f) this._set.add(c); else this._set.delete(c);
        return !!f;
      },
      contains(c) { return this._set.has(c); },
    },
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'value') this.value = String(v);
      if (k === 'hidden') this.hidden = (v !== false && v !== 'false');
    },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    append(...nodes) {
      for (const n of nodes) {
        if (n == null || n === false) continue;
        const c = (n && n.nodeType) ? n : { nodeType: 3, textContent: String(n), parentNode: this };
        c.parentNode = this;
        this.children.push(c);
      }
    },
    replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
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
      if (ev === 'keydown' && typeof this.onkeydown === 'function') this.onkeydown(e);
      if (ev === 'change' && typeof this.onchange === 'function') this.onchange(e);
      if (ev === 'input' && typeof this.oninput === 'function') this.oninput(e);
      return e;
    },
    focus() {},
    getBoundingClientRect() { return { left: 100, top: 40, bottom: 64, right: 160, width: 60, height: 24 }; },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of (n.children || [])) {
          if (c.nodeType === 1) {
            if (sel === 'button' && c.tagName === 'BUTTON') out.push(c);
            else if (sel.startsWith('#') && c.id === sel.slice(1)) out.push(c);
            else if (sel.startsWith('.') && c.classList && c.classList.contains(sel.slice(1))) out.push(c);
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
global.document = {
  body, activeElement: body, documentElement: { dataset: { theme: 'dark' } },
  createElement: (tag) => makeEl(tag), createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
  querySelector: (sel) => body.querySelector(sel), querySelectorAll: (sel) => body.querySelectorAll(sel), addEventListener() {},
};
global.window = global;
global.HX_TOKEN = 'test-token';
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
load('export_dialog.js');

const toasts = [];
HX.toast = (msg) => toasts.push(msg);
HX.modalOpen = () => false;
HX.arrange = { dirty: false };
HX.pos = () => 0;

function makeRpcLiveEngine(initRegs, opts) {
  const options = opts || {};
  const spb = 24000;
  let seq = 100;
  let regs = initRegs.map((r) => Object.assign({ sourceOffset: 0, muted: false }, r));
  let savedRegs = regs.map((r) => Object.assign({}, r));
  let undoStack = [];
  let redoStack = [];
  const toolLog = [];
  const exportCalls = [];
  const snapRegs = (src) => (src || regs).map((r) => Object.assign({}, r));
  const pushStep = (name) => { undoStack.push({ n: name, s: snapRegs() }); redoStack = []; };

  const tracksMeta = options.tracks || [
    { id: 't1', name: 'Drums', type: 'audio_track', trackNumber: 1, presentationOrder: 0 },
    { id: 'master', name: 'Master', type: 'master_bus', trackNumber: 2, presentationOrder: 1 },
  ];

  HX.mcp.connected = true;
  HX.mcp.tools = (options.tools || [
    'region_remove', 'region_split', 'region_move_to_sample',
    'region_copy_to_sample', 'region_resize_samples', 'region_mute',
    'region/rename', 'region_get_info', 'track_get_regions', 'tracks_list',
    'track_get_info', 'session_get_info', 'markers_list',
    'session_undo', 'session_redo', 'session_save', 'session_export_mix', 'stems_export',
  ]).slice();
  HX.mcp.has = (t) => HX.mcp.tools.includes(t);

  HX.api.inApp = true;
  HX.api._fetch = async (url, init) => {
    const bodyObj = init && init.body ? JSON.parse(init.body) : {};
    if (url === '/api/daw/save') {
      await HX.mcp.rpc('tools/call', { name: 'session_save', arguments: {} });
      return { ok: true, status: 200, statusText: 'OK', async json() { return { ok: true, dirty: false }; } };
    }
    if (url === '/api/daw/export-prepare') {
      return { ok: true, status: 200, statusText: 'OK', async json() { return { folder: '/tmp/exports', wav_path: '/tmp/exports/' + (bodyObj.name || 'out') + '.wav', final_path: '/tmp/exports/' + (bodyObj.name || 'out') + '.wav', needs_transcode: false }; } };
    }
    return { ok: true, status: 200, statusText: 'OK', async json() { return {}; } };
  };

  const execTool = async (tool, args) => {
    args = args || {};
    toolLog.push({ tool, args: Object.assign({}, args) });
    if (!HX.mcp.tools.includes(tool) && tool !== 'track_get_regions' && tool !== 'session_get_info' && tool !== 'tracks_list' && tool !== 'track_get_info' && tool !== 'markers_list') {
      throw new Error('Unknown tool: ' + tool);
    }
    if (tool === 'session_get_info') {
      return { sessionName: options.sessionName || 'LiveDemo', sampleRate: 48000, tempoBpm: 120 };
    }
    if (tool === 'tracks_list') {
      return { tracks: tracksMeta.map((t) => Object.assign({}, t)) };
    }
    if (tool === 'track_get_info') {
      return { id: args.id, fader: { db: 0 }, pan: { position: 0.5 }, mute: false, solo: false, recEnabled: false, sends: [], plugins: [] };
    }
    if (tool === 'markers_list') {
      return { markers: [] };
    }
    if (tool === 'track_get_regions') {
      const tid = args.id || args.track_id;
      return { regions: regs.filter((r) => r.trackId === tid).map((r) => Object.assign({}, r)) };
    }
    if (tool === 'region_get_info') {
      const r = regs.find((x) => x.regionId === (args.regionId || args.region_id));
      return r ? { gainDb: 0, fadeInSamples: 64, fadeOutSamples: 64, muted: !!r.muted } : { gainDb: 0 };
    }
    if (tool === 'region_get_peaks') return { peaks: [0, 0] };
    if (tool === 'region/rename' || tool === 'region_rename') {
      const id = args.region_id || args.regionId;
      const r = regs.find((x) => x.regionId === id);
      if (!r) throw new Error('region not found: ' + id);
      pushStep('rename region');
      r.name = String(args.name || '');
      return { regionId: r.regionId, name: r.name, undoStep: 'rename region' };
    }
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
    if (tool === 'session_save') {
      savedRegs = snapRegs();
      return { ok: true };
    }
    if (tool === 'session_export_mix' || tool === 'stems_export') {
      const endS = args.end_samples != null
        ? args.end_samples
        : regs.reduce((m, r) => Math.max(m, r.startSample + r.lengthSamples), 0);
      exportCalls.push({ tool, args: Object.assign({}, args), effectiveEndSamples: endS });
      return { jobId: 'job_' + exportCalls.length, state: 'done', end_samples: endS };
    }
    if (tool === 'export_status') {
      return { jobId: args.job_id, state: 'done', progress: 1 };
    }
    return {};
  };

  HX.mcp.rpc = async (method, params) => {
    if (method === 'tools/list') return { tools: HX.mcp.tools.map((name) => ({ name })) };
    if (method === 'tools/call') {
      const sc = await execTool(params.name, params.arguments || {});
      return { structuredContent: sc };
    }
    return {};
  };

  return {
    spb,
    execTool,
    toolLog,
    exportCalls,
    getSavedRegs: () => snapRegs(savedRegs).sort((a, b) => a.startSample - b.startSample).map((r) => ({
      id: r.regionId,
      name: r.name,
      start: r.startSample / spb,
      len: r.lengthSamples / spb,
      srcOff: r.sourceOffset / spb,
      muted: !!r.muted,
      source: r.sourceName,
    })),
    reopen: async () => {
      regs = snapRegs(savedRegs);
      undoStack = [];
      redoStack = [];
      return HX.loadFromEngine();
    },
    getRegs: () => regs.slice().sort((a, b) => a.startSample - b.startSample).map((r) => ({
      id: r.regionId,
      name: r.name,
      start: r.startSample / spb,
      len: r.lengthSamples / spb,
      srcOff: r.sourceOffset / spb,
      muted: !!r.muted,
      source: r.sourceName,
    })),
    uiClips: (tid) => HX.track(tid).clips.slice().sort((a, b) => a.start - b.start).map((c) => ({
      id: c.id, name: c.name, start: c.start, len: c.len, muted: !!c.muted,
    })),
  };
}

function makeLiveEngine(initRegs) {
  return makeRpcLiveEngine(initRegs, {
    tools: [
      'region_remove', 'region_split', 'region_move_to_sample',
      'region_copy_to_sample', 'region_resize_samples', 'region_mute',
      'region_get_info', 'track_get_regions', 'session_undo', 'session_redo',
    ],
  });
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

    _ENGINE = r"""
const B = 24000, SR = 48000;
let regs = [
  { regionId: '1', trackId: 't1', name: 'Long', startSample: 3 * B, lengthSamples: 12 * B, off: 0, fadeInSamples: 20000, fadeOutSamples: 30000 },
  { regionId: '2', trackId: 't1', name: 'In', startSample: 5 * B, lengthSamples: 2 * B, off: 0, fadeInSamples: 64, fadeOutSamples: 64 },
];
let line = [{ time: 0, value: 0 }, { time: 2, value: 0 }, { time: 2.6, value: -1.5 }, { time: 3.2, value: -3 }, { time: 9, value: -3 }];
let seq = 10, refuseLine = false;
const calls = [];
const id = () => String(++seq);
const cut = (r, at) => {                          // both parts get a new id, as in the engine
  const a = Object.assign({}, r, { regionId: id(), lengthSamples: at - r.startSample, fadeOutSamples: 64 });
  const b = Object.assign({}, r, { regionId: id(), startSample: at, lengthSamples: r.startSample + r.lengthSamples - at, off: r.off + at - r.startSample, fadeInSamples: 64 });
  regs = regs.filter((x) => x !== r).concat([a, b]);
};
const at = (x) => { const r = regs.find((y) => y.regionId === x); if (!r) throw new Error('Region has no playlist'); return r; };
const ends = (r) => r.startSample + r.lengthSamples;
const tools = {
  track_get_regions: () => ({ regions: regs.map((r) => Object.assign({}, r)) }),
  region_get_info: (a) => Object.assign({}, at(a.regionId)),
  region_split: (a) => cut(at(a.regionId), a.sample),
  region_remove: (a) => { const r = at(a.region_id); regs = regs.filter((x) => x !== r); },
  region_move_to_sample: (a) => { at(a.regionId).startSample = a.sample; },
  region_resize_samples: (a) => { const r = at(a.regionId); r.off += a.startSample - r.startSample; r.startSample = a.startSample; r.lengthSamples = a.endSample - a.startSample; },
  region_copy_to_sample: (a) => { const r = Object.assign({}, at(a.regionId), { regionId: id(), startSample: a.sample }); regs.push(r); return { regionId: r.regionId }; },
  region_set_fades: (a) => { const r = at(a.region_id); if (a.fade_in_samples != null) r.fadeInSamples = a.fade_in_samples; if (a.fade_out_samples != null) r.fadeOutSamples = a.fade_out_samples; },
  region_mute: (a) => { at(a.region_id).muted = a.muted; },
  session_insert_time: (a) => {
    regs.filter((r) => r.startSample < a.at_sample && ends(r) > a.at_sample).forEach((r) => cut(r, a.at_sample));
    regs.forEach((r) => { if (r.startSample >= a.at_sample) r.startSample += a.length_samples; });
    line.forEach((p) => { if (p.time >= a.at_sample / SR) p.time += a.length_samples / SR; });
  },
  session_delete_time: (a) => {
    const full = regs.filter((r) => r.startSample < a.end_sample && ends(r) > a.start_sample);
    if (full.length) throw new Error('not empty');
    regs.forEach((r) => { if (r.startSample >= a.end_sample) r.startSample -= a.end_sample - a.start_sample; });
  },
  automation_list: () => ({ controls: [{ control: 'gain', name: 'Fader', state: 'play' }] }),
  automation_get: () => ({ pointList: line.map((p) => Object.assign({}, p)) }),
  automation_write: (a) => { if (refuseLine) throw new Error('not written'); },
  session_undo: () => ({}), session_redo: () => ({}), tempo_get_map: () => ({}),
};
HX.mcp.connected = true; HX.mcp.tools = Object.keys(tools); HX.mcp.has = (t) => HX.mcp.tools.includes(t);
delete HX.mcp.trackRegions;
HX.mcp.call = async (t, a) => { const r = tools[t](a || {}); if (!/get|list/.test(t)) calls.push([t, a]); return r || {}; };
HX.refreshRegions = async () => {};
HX.auto = { reloadShown: async () => { calls.push(['lines read again', {}]); } };
HX.S.session = {
  name: 'T', tempo: 120, sampleRate: SR, lengthBeats: 32, returns: [], master: { id: 'm', isMaster: true, clips: [] },
  tracks: [{ id: 't1', name: 'Vox', kind: 'audio', real: true, clips: [
    { id: '1', name: 'Long', kind: 'audio', real: true, start: 3, len: 12 }, { id: '2', name: 'In', kind: 'audio', real: true, start: 5, len: 2 }] }],
};
const shown = () => regs.map((r) => [r.name, r.startSample / B, r.lengthSamples / B, r.off / B, r.fadeInSamples, r.fadeOutSamples]).sort((a, b) => a[1] - b[1] || b[2] - a[2]);
const wait = () => new Promise((r) => setTimeout(r, 60));
"""

    def test_a_clip_across_the_end_of_the_bars_is_duplicated_with_its_automation(self):
        res = _exec_live(self._ENGINE + r"""
HX.timeOps.duplicateTime({ start: 4, end: 8 }); await wait();
const w = calls.find((c) => c[0] === 'automation_write');
console.log(JSON.stringify({ regs: shown(), w: w && w[1], names: calls.map((c) => c[0]), toasts }));
""")
        self.assertEqual(res["toasts"], [])
        self.assertEqual(res["regs"], [["Long", 3, 5, 0, 20000, 64], ["In", 5, 2, 0, 64, 64],
                                       ["Long", 8, 4, 1, 64, 64], ["In", 9, 2, 0, 64, 64], ["Long", 12, 7, 5, 64, 30000]])
        w = res["w"]
        self.assertEqual((w["mode"], w["curve"]), ("replace-range", "s_curve"))
        self.assertEqual([(w["points"][k]["time"], round(w["points"][k]["value"], 3)) for k in (0, -1)], [(4, -3), (6, -3)])
        self.assertTrue(all(-3.001 <= p["value"] <= 0 for p in w["points"]))
        self.assertGreater(max(p["value"] for p in w["points"]), -2.9)
        self.assertIn("lines read again", res["names"])

    def test_the_engine_deletes_time_only_from_an_empty_range(self):
        """Clips its delete-time cuts or takes out are lost to the Undo and Redo of the clip edits around it."""
        res = _exec_live(self._ENGINE + r"""
HX.timeOps.deleteTime({ start: 4, end: 8 }); await wait();
const one = shown(), names = calls.map((c) => c[0]), steps = HX.S.history[0].ops[0].engineSteps.slice();
console.log(JSON.stringify({ one, names, steps, toasts }));
""")
        self.assertEqual(res["toasts"], [])
        self.assertEqual(res["one"], [["Long", 3, 1, 0, 20000, 64], ["Long", 4, 7, 5, 64, 30000]])
        self.assertEqual(res["names"][:5], ["region_split", "region_split", "region_remove", "region_remove", "session_delete_time"])
        self.assertEqual(len(res["steps"]), 5)

    def test_pasted_bars_bring_their_automation_and_say_when_they_cannot(self):
        res = _exec_live(self._ENGINE + r"""
HX.timeOps.cutTime({ start: 4, end: 8 }); await wait();
line = [{ time: 0, value: 0 }, { time: 9, value: 0 }];
HX.timeOps.pasteTime(6); await wait();
const w = calls.filter((c) => c[0] === 'automation_write').map((c) => c[1]);
refuseLine = true;
HX.timeOps.pasteTime(20); await wait();
console.log(JSON.stringify({ regs: shown().filter((r) => r[1] < 20), w, toasts }));
""")
        self.assertEqual(len(res["w"]), 1)
        self.assertEqual([(res["w"][0]["points"][k]["time"], res["w"][0]["points"][k]["value"]) for k in (0, -1)], [(3, 0), (5, 0)])
        self.assertLess(min(p["value"] for p in res["w"][0]["points"]), -1)
        self.assertEqual(res["toasts"], ["Not copied with the bars: the automation of Fader on Vox"])
        self.assertIn(["Long", 6, 4, 1, 64, 64], res["regs"])

    # clip edits on the same small engine: what the engine answers and refuses as measured on the real one
    _CLIPS = _ENGINE + r"""
regs = [{ regionId: '1', trackId: 't1', name: 'Long', startSample: 4 * B, lengthSamples: 8 * B, off: 2 * B, fadeInSamples: 5000, fadeOutSamples: 7000 }];
HX.S.session.tracks[0].clips = [{ id: '1', name: 'Long', kind: 'audio', real: true, start: 4, len: 8 }];
HX.S.session.tracks.push({ id: 't2', name: 'Keys', kind: 'audio', real: true, clips: [] });
const plainCut = tools.region_split, info = tools.region_get_info, gone = Object.assign({}, regs[0]);
tools.region_split = (a) => { const was = new Set(regs); plainCut(a); return { createdRegions: regs.filter((r) => !was.has(r)).map((r) => ({ regionId: r.regionId, startSample: r.startSample })) }; };
tools.region_get_info = (a) => { const r = info(a); return Object.assign(r, { sourceStartSamples: r.off, sourceFileLengthSamples: 12 * B }); };
tools.region_get_warp = () => ({ warped: false, anchors: [] });
tools.region_set_warp = (a) => ({ regionId: a.region_id });
tools.track_get_regions = (a) => ({ regions: regs.filter((r) => r.trackId === a.id).map((r) => Object.assign({}, r)) });
let slot = null;
tools.cue_list = () => ({ tracks: [{ trackId: 't1', slots: [{ slot: 0, empty: false }, { slot: 1, empty: true }] }] });
tools.cue_set_clip = (a) => { slot = a.clear ? null : a; };
tools.cue_capture_to_arrangement = (a) => { const r = Object.assign({}, gone, { regionId: id(), startSample: a.at_sample }); regs.push(r); return { regionId: r.regionId }; };
HX.mcp.tools = Object.keys(tools);
const steps = () => HX.S.history[HX.S.history.length - 1].ops.map((o) => o.engineSteps);
"""

    def test_a_clip_that_was_cut_is_pasted_whole(self):
        res = _exec_live(self._CLIPS + r"""
HX.cutClip('1'); await wait();
const left = regs.length;
HX.pasteClip('t1', 20); await wait();
console.log(JSON.stringify({ left, regs: shown(), slot, steps: steps(), used: calls.filter((c) => c[0] === 'cue_set_clip').map((c) => c[1].slot), toasts }));
""")
        self.assertEqual((res["left"], res["slot"]), (0, None))
        self.assertEqual(res["regs"], [["Long", 20, 8, 2, 5000, 7000]])
        self.assertEqual(res["steps"], [["capture cue to arrangement"]])
        self.assertEqual(res["used"], [1, 1])
        self.assertFalse([t for t in res["toasts"] if "refused" in t], res["toasts"])

    def test_a_selection_inside_a_clip_is_deleted_exactly(self):
        res = _exec_live(self._CLIPS + r"""
HX.S.ui.timeSel = { start: 6, end: 8, trackIds: ['t1'] };
HX.deleteTimeSelection(); await wait();
console.log(JSON.stringify({ regs: shown(), steps: steps() }));
""")
        self.assertEqual(res["regs"], [["Long", 4, 2, 2, 5000, 64], ["Long", 8, 4, 6, 64, 7000]])
        self.assertEqual(res["steps"], [["split region", "resize region"]])

    def test_an_edit_refused_half_way_is_taken_back(self):
        res = _exec_live(self._CLIPS + r"""
tools.region_resize_samples = () => { throw new Error('refused'); };
HX.S.ui.timeSel = { start: 6, end: 8, trackIds: ['t1'] };
HX.deleteTimeSelection(); await wait();
console.log(JSON.stringify({ undo: calls.filter((c) => c[0] === 'session_undo').map((c) => c[1]) }));
""")
        self.assertEqual(res["undo"], [{"count": 1}])

    def test_a_stretched_clip_gets_its_new_length_and_says_when_it_cannot(self):
        res = _exec_live(self._CLIPS + r"""
const st = (len) => HX.commit('Stretch', [{ trackId: 't1', param: 'regionStretch', key: '1', before: { start: 4, len: 8, stretchFactor: 1, warped: false }, after: { start: 4, len, stretchFactor: len / 8, warped: true } }]);
st(10); await wait();
const one = shown(), names = steps(), warp = calls.find((c) => c[0] === 'region_set_warp')[1].anchors;
calls.length = 0;
st(16); await wait();
console.log(JSON.stringify({ one, names, warp, after: calls.map((c) => c[0]), toasts }));
""")
        b = 24000
        self.assertEqual([r[1:3] for r in res["one"]], [[4, 10]])
        self.assertEqual(res["names"], [["warp region", "resize region"]])
        self.assertEqual(res["warp"], [{"source_sample": 2 * b, "timeline_sample": 4 * b}, {"source_sample": 10 * b, "timeline_sample": 14 * b}])
        self.assertNotIn("region_set_warp", res["after"])
        self.assertTrue(any("cannot be longer than its audio file" in t for t in res["toasts"]), res["toasts"])

    # a song with a tempo change at bar 4 (12 quarters, 6 s) and 7/8 from bar 5; the engine keeps the map in bars and beats
    _TEMPO = r"""
let tp = [{ bar: 1, beat: 1, bpm: 120 }, { bar: 4, beat: 1, bpm: 90 }], mt = [{ bar: 1, num: 4, den: 4 }, { bar: 5, num: 7, den: 8 }];
const quarter = (bar, beat) => { let q = 0; for (let b = 1; b < bar; b++) { const m = mt.filter((x) => x.bar <= b).pop(); q += m.num * 4 / m.den; } return q + (beat - 1) * 4 / mt.filter((x) => x.bar <= bar).pop().den; };
const mapNow = () => {
  const T = []; let t = 0, q = 0, b = 0;
  for (const p of tp) { const x = quarter(p.bar, p.beat); if (T.length) t += (x - q) * 60 / b; q = x; b = p.bpm; T.push({ time: t, sample: Math.round(t * SR), quarters: x, bpm: p.bpm, bpmEnd: p.bpm_end || p.bpm, ramped: !!p.bpm_end, noteType: 4, bbt: { bar: p.bar, beat: p.beat } }); }
  const sec = (x) => { const p = T.filter((y) => y.quarters <= x + 1e-9).pop(); return p.time + (x - p.quarters) * 60 / p.bpm; };
  return { tempos: T, meters: mt.map((m) => ({ time: sec(quarter(m.bar, 1)), bbt: { bar: m.bar }, divisionsPerBar: m.num, noteValue: m.den })), bbtMarkers: [] };
};
tools.tempo_get_map = mapNow;
tools.tempo_set_points = (a) => { tp = a.points.map((p) => Object.assign({}, p)); };
tools.tempo_set_meter = (a) => { mt = mt.filter((m) => m.bar !== a.bar); if (!a.remove) mt.push({ bar: a.bar, num: a.divisions_per_bar, den: a.note_value }); mt.sort((x, y) => x.bar - y.bar); };
HX.mcp.tools = Object.keys(tools);
const song = () => ({ tp: tp.map((p) => [p.bar, p.beat, p.bpm]), mt: mt.map((m) => [m.bar, m.num, m.den]) });
const engineOnly = () => calls.filter((c) => /_time$/.test(c[0])).map((c) => c[1].move_tempo);
"""

    def test_tempo_and_time_signature_changes_go_with_their_bars(self):
        """The engine's own move puts them on the wrong bar, so the page writes the map that belongs to the new bars."""
        for what, js, want in (
            ("insert", "HX.timeOps.insertSilence({ start: 4, end: 8 })", ([[1, 1, 120], [5, 1, 90]], [[1, 4, 4], [6, 7, 8]])),
            ("delete before", "HX.timeOps.deleteTime({ start: 4, end: 8 })", ([[1, 1, 120], [3, 1, 90]], [[1, 4, 4], [4, 7, 8]])),
            # bar 3 and the bar at 90: what comes after keeps its 90
            ("delete over it", "HX.timeOps.deleteTime({ start: 8, end: 8 + 4 + 16 / 3 })", ([[1, 1, 120], [3, 1, 90]], [[1, 4, 4], [3, 7, 8]])),
            ("duplicate over it", "HX.timeOps.duplicateTime({ start: 8, end: 8 + 4 + 16 / 3 })",
             ([[1, 1, 120], [4, 1, 90], [5, 1, 120], [6, 1, 90]], [[1, 4, 4], [7, 7, 8]])),
        ):
            with self.subTest(what):
                res = _exec_live(self._ENGINE + self._TEMPO + js + r"""; await wait();
console.log(JSON.stringify({ song: song(), moved: engineOnly(), steps: HX.S.history[0].ops[0].engineSteps, n: calls.filter((c) => !/again/.test(c[0])).length, toasts }));
""")
                self.assertEqual((res["song"]["tp"], res["song"]["mt"]), want)
                self.assertEqual(res["moved"], [False])
                self.assertEqual(len(res["steps"]), res["n"])
                self.assertIn("set tempo map", res["steps"])
                self.assertEqual(res["toasts"], [])

    def test_while_time_goes_in_or_out_the_song_has_one_tempo_from_there_on(self):
        """MIDI clips and markers are kept by their beat: so all of them move by the beats that come or go."""
        res = _exec_live(self._ENGINE + self._TEMPO + r"""
HX.timeOps.deleteTime({ start: 8, end: 8 + 4 + 16 / 3 }); await wait();
const i = calls.findIndex((c) => c[0] === 'session_delete_time');
console.log(JSON.stringify(calls[i - 1]));
""")
        self.assertEqual(res[0], "tempo_set_points")
        pts = res[1]["points"]
        self.assertEqual([(p["bar"], p["beat"]) for p in pts], [(1, 1), (3, 1)])
        self.assertAlmostEqual(pts[1]["bpm"], 8 * 60 / (2 + 8 / 3), places=2)     # 8 beats in the 4.67 s that go

    def test_pasted_bars_bring_their_tempo_and_a_song_in_one_tempo_is_left_alone(self):
        res = _exec_live(self._ENGINE + self._TEMPO + r"""
HX.timeOps.cutTime({ start: 12, end: 12 + 16 / 3 }); await wait();
const afterCut = song();
HX.timeOps.pasteTime(4); await wait();
const pasted = song();
tp = [{ bar: 1, beat: 1, bpm: 120 }]; mt = [{ bar: 1, num: 4, den: 4 }]; calls.length = 0;
HX.timeOps.insertSilence({ start: 4, end: 8 }); await wait();
console.log(JSON.stringify({ cut: afterCut, pasted, plain: calls.map((c) => c[0]).filter((c) => /tempo/.test(c)), moved: engineOnly() }));
""")
        self.assertEqual(res["cut"], {"tp": [[1, 1, 120], [4, 1, 90]], "mt": [[1, 4, 4], [4, 7, 8]]})
        self.assertEqual(res["pasted"], {"tp": [[1, 1, 120], [2, 1, 90], [3, 1, 120], [5, 1, 90]], "mt": [[1, 4, 4], [5, 7, 8]]})
        self.assertEqual((res["plain"], res["moved"]), ([], [None]))

    def test_the_engine_is_asked_for_the_transport_after_a_tempo_change(self):
        """Until then it works out where MIDI clips are with the tempos from before."""
        res = _exec_live(r"""
const said = [];
const answers = { session_undo: { nextRedo: 'set tempo map' }, session_redo: { nextUndo: 'move region' } };
HX.mcp.rpc = async (m, p) => { said.push(p.name); return { structuredContent: answers[p.name] || {} }; };
for (const [t, a] of [['tempo_set_points', { points: [] }], ['region_move_to_sample', {}], ['tempo_set_meter', { bar: 2 }], ['session_undo', { count: 1 }], ['session_redo', { count: 1 }], ['session_redo', { count: 3 }]]) await HX.mcp.call(t, a, { quiet: true });
console.log(JSON.stringify(said));
""")
        self.assertEqual(res, ["tempo_set_points", "transport_get_state", "region_move_to_sample", "tempo_set_meter", "transport_get_state",
                               "session_undo", "transport_get_state", "session_redo", "session_redo", "transport_get_state"])

    _MOVE = r"""
const locked = { on: false };
HX.auto.isLocked = () => locked.on;
const lines = { t1: { gain: line, pan_azimuth: [{ time: 0, value: 0 }, { time: 3, value: 0.5 }, { time: 4, value: -0.5 }, { time: 7, value: 0 }] }, t2: {} };
lines.t1.gain = [{ time: 0, value: 0 }, { time: 2.5, value: 0 }, { time: 4, value: -3 }, { time: 5.5, value: 0 }];
tools.automation_list = (a) => ({ controls: ['gain', 'pan_azimuth'].map((c) => ({ control: c, name: c, state: lines[a.track_id][c] ? 'play' : 'manual', points: (lines[a.track_id][c] || []).length, current: 0 })) });
tools.automation_get = (a) => ({ pointList: (lines[a.track_id][a.control] || []).map((p) => Object.assign({}, p)) });
const at2 = (pts, t) => { let v = pts[0].value; for (let i = 1; i < pts.length; i++) { const a = pts[i - 1], b = pts[i]; if (t >= a.time) v = t >= b.time ? b.value : a.value + (b.value - a.value) * (t - a.time) / (b.time - a.time); } return Math.round(v * 1000) / 1000; };
const written = () => calls.filter((c) => c[0] === 'automation_write').map((c) => c[1]);
const move = (to, track) => HX.commit('Move', [{ trackId: 't1', param: 'regionMove', key: '1', before: { trackId: 't1', start: 4 }, after: { trackId: track || 't1', start: to } }]);
"""

    def test_the_automation_goes_with_a_moved_clip_in_the_same_undo_step(self):
        res = _exec_live(self._CLIPS + self._MOVE + r"""
move(20); await wait();
const w = written(), names = steps(), order = calls.map((c) => c[0]);
const gain = w.find((x) => x.control === 'gain'), pan = w.find((x) => x.control === 'pan_azimuth');
await HX.undo(); await wait();
const undone = calls.filter((c) => c[0] === 'session_undo').length;
console.log(JSON.stringify({ names, order, undone, gain: [3, 4, 5, 11, 12, 13].map((t) => at2(gain.points, t)), mode: [gain.mode, gain.curve, pan.mode],
  pan: [3, 4, 5, 10.5, 11, 12].map((t) => at2(pan.points, t)) }));
""")
        self.assertEqual(res["names"], [["move region", "write automation", "write automation"]])
        self.assertEqual(res["order"][0], "region_move_to_sample")
        self.assertEqual(res["mode"], ["replace-range", "s_curve", "replace-all"])
        # the clip was at 2 to 6 s and is now at 10 to 14 s: its dip is under it, and gone from where it was
        self.assertEqual(res["gain"][:3], [0, 0, 0])
        self.assertEqual(res["gain"][4], -3)
        self.assertEqual(res["pan"][4:], [0.5, -0.5])
        self.assertGreater(res["undone"], 0)

    def test_the_automation_goes_to_the_other_track_and_stays_when_envelopes_are_locked(self):
        res = _exec_live(self._CLIPS + self._MOVE + r"""
move(4, 't2'); await wait();
const across = written().map((w) => [w.track_id, w.control]);
calls.length = 0; locked.on = true;
HX.commit('Move', [{ trackId: 't2', param: 'regionMove', key: '1', before: { trackId: 't2', start: 4 }, after: { trackId: 't2', start: 8 } }]); await wait();
const lockedWrites = written().length;
calls.length = 0; locked.on = false;
tools.automation_write = () => { throw new Error('not written'); };
regs.forEach((r) => { r.trackId = 't1'; });
HX.track('t1').clips = [{ id: '1', name: 'Long', kind: 'audio', real: true, start: 4, len: 8 }]; HX.track('t2').clips = [];
move(20); await wait();
console.log(JSON.stringify({ across, lockedWrites, toasts, moved: shown().map((r) => r[1]) }));
""")
        self.assertEqual(sorted(res["across"]), [["t1", "gain"], ["t1", "pan_azimuth"], ["t2", "gain"], ["t2", "pan_azimuth"]])
        self.assertEqual(res["lockedWrites"], 0)
        self.assertEqual(res["moved"], [20])
        self.assertIn("The clip moved, but its automation stayed: gain on Vox, pan_azimuth on Vox", res["toasts"])

    def test_r_b3_3_followup_cut_save_reopen_leaves_no_holding_regions(self):
        res = _exec_live(r"""
const spb = 24000;
const eng = makeRpcLiveEngine([
  { regionId: 'r1', trackId: 't1', name: 'Beat', type: 'audio', sourceName: 'beat.wav', startSample: 4 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
  { regionId: 'r2', trackId: 't1', name: 'Fill', type: 'audio', sourceName: 'fill.wav', startSample: 12 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
]);
await HX.loadFromEngine();
const initialLen = HX.S.session.lengthBeats;

HX.timeOps.cutTime({ start: 4, end: 8 });
await new Promise((r) => setTimeout(r, 40));
const regsAfterCut = eng.getRegs();
const uiAfterCut = eng.uiClips('t1');
const holdRecAfterCut = Object.assign({}, HX.S.session.holdingRegions || {});

await HX.mcp.save();
await eng.reopen();
const regsAfterReopen = eng.getRegs();
const uiAfterReopen = eng.uiClips('t1');
const holdRecAfterReopen = Object.assign({}, HX.S.session.holdingRegions || {});
const clipAfterReopen = HX.timeOps.clipboard;
const lenAfterReopen = HX.S.session.lengthBeats;

// Also verify save removes unreferenced holding regions BEFORE persisting when history & clipboard are cleared
HX.timeOps.cutTime({ start: 4, end: 12 });
await new Promise((r) => setTimeout(r, 40));
const midRegs = eng.getRegs();
HX.S.history = [];
HX.S.future = [];
await HX.timeOps.clearClipboard();
await HX.mcp.save();
const savedAfterClean = eng.getSavedRegs();

console.log(JSON.stringify({
  initialLen, regsAfterCut, uiAfterCut, holdRecAfterCut,
  regsAfterReopen, uiAfterReopen, holdRecAfterReopen, clipAfterReopen, lenAfterReopen,
  midRegs, savedAfterClean,
}));
""")
        self.assertEqual(len(res["uiAfterCut"]), 1)
        hold_regs = [r for r in res["regsAfterCut"] if str(r.get("name", "")).startswith("⧗hx-hold:")]
        self.assertEqual(len(hold_regs), 1)
        self.assertEqual(hold_regs[0]["name"], "⧗hx-hold:r1")
        self.assertTrue(hold_regs[0]["muted"])
        self.assertIn(hold_regs[0]["id"], res["holdRecAfterCut"])
        # Reopen cleans all holding regions (history & clipboard empty)
        self.assertEqual(
            [(r["id"], r["name"], r["start"], r["len"], r["muted"]) for r in res["regsAfterReopen"]],
            [("r2", "Fill", 8, 4, False)],
        )
        self.assertEqual([(c["id"], c["start"], c["len"]) for c in res["uiAfterReopen"]], [("r2", 8, 4)])
        self.assertEqual(res["holdRecAfterReopen"], {})
        self.assertIsNone(res["clipAfterReopen"])
        self.assertEqual(res["lenAfterReopen"], res["initialLen"])
        # Pre-save cleanup strips unreferenced holds even before reopen
        self.assertEqual(res["savedAfterClean"], [])

    def test_r_b3_3_followup_cut_paste_undo2_redo2_preserves_names_and_original(self):
        res = _exec_live(r"""
const spb = 24000;
const eng = makeRpcLiveEngine([
  { regionId: 'r1', trackId: 't1', name: 'Beat', type: 'audio', sourceName: 'beat.wav', startSample: 4 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
  { regionId: 'r2', trackId: 't1', name: 'Fill', type: 'audio', sourceName: 'fill.wav', startSample: 12 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
]);
await HX.loadFromEngine();
const orig = eng.getRegs();

HX.timeOps.cutTime({ start: 4, end: 8 });
await new Promise((r) => setTimeout(r, 40));
const afterCutHoldKeys = Object.keys(HX.S.session.holdingRegions || {});

HX.timeOps.pasteTime(12);
await new Promise((r) => setTimeout(r, 40));
const afterPaste = eng.getRegs();
const holdAfterPaste = Object.keys(HX.S.session.holdingRegions || {});

await HX.undo();
const afterUndo1 = eng.getRegs();
const holdAfterUndo1 = Object.keys(HX.S.session.holdingRegions || {});

await HX.undo();
const afterUndo2 = eng.getRegs();
const holdAfterUndo2 = Object.keys(HX.S.session.holdingRegions || {});

await HX.redo();
const afterRedo1 = eng.getRegs();
const holdAfterRedo1 = Object.keys(HX.S.session.holdingRegions || {});

await HX.redo();
const afterRedo2 = eng.getRegs();
const holdAfterRedo2 = Object.keys(HX.S.session.holdingRegions || {});

console.log(JSON.stringify({
  orig, afterCutHoldKeys, afterPaste, holdAfterPaste,
  afterUndo1, holdAfterUndo1, afterUndo2, holdAfterUndo2,
  afterRedo1, holdAfterRedo1, afterRedo2, holdAfterRedo2,
}));
""")
        self.assertEqual(len(res["afterCutHoldKeys"]), 1)
        self.assertEqual(res["holdAfterPaste"], [])
        self.assertEqual(
            [(r["name"], r["start"], r["len"], r["muted"], r["source"]) for r in res["afterPaste"]],
            [("Fill", 8, 4, False, "fill.wav"), ("Beat", 12, 4, False, "beat.wav")],
        )
        self.assertEqual(len(res["holdAfterUndo1"]), 1)
        self.assertEqual(res["holdAfterUndo2"], [])
        self.assertEqual(res["afterUndo2"], res["orig"])
        self.assertEqual(len(res["holdAfterRedo1"]), 1)
        self.assertEqual(res["holdAfterRedo2"], [])
        self.assertEqual(res["afterRedo2"], res["afterPaste"])

    def test_r_b3_3_followup_session_end_unchanged_and_export_ends_with_the_song_after_cut(self):
        res = _exec_live(r"""
const spb = 24000;
const eng = makeRpcLiveEngine([
  { regionId: 'r1', trackId: 't1', name: 'Beat', type: 'audio', sourceName: 'beat.wav', startSample: 4 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
  { regionId: 'r2', trackId: 't1', name: 'Fill', type: 'audio', sourceName: 'fill.wav', startSample: 12 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
]);
await HX.loadFromEngine();
HX.S.session.loop = { on: false, enabled: false, start: 0, end: 4 };
const lenBefore = HX.S.session.lengthBeats;

HX.exportDialog.open();
const exportEndBefore = HX.exportDialog.buildPayload().args.end_samples;
HX.exportDialog.close();

HX.timeOps.cutTime({ start: 4, end: 8 });
await new Promise((r) => setTimeout(r, 40));
const lenAfterCut = HX.S.session.lengthBeats;

await HX.refreshRegions(['t1']);
const lenAfterRefresh = HX.S.session.lengthBeats;

await HX.reloadKeepingHistory();
const lenAfterReloadKeep = HX.S.session.lengthBeats;

HX.exportDialog.open();
const exportEndAfter = HX.exportDialog.buildPayload().args.end_samples;
HX.exportDialog.close();

await HX.mcp.call('session_export_mix', { path: '/tmp/mix.wav' });
const directMixCall = eng.exportCalls[eng.exportCalls.length - 1];

console.log(JSON.stringify({
  lenBefore, lenAfterCut, lenAfterRefresh, lenAfterReloadKeep,
  exportEndBefore, exportEndAfter, directMixCall,
}));
""")
        self.assertEqual(res["lenAfterCut"], res["lenBefore"])
        self.assertEqual(res["lenAfterRefresh"], res["lenBefore"])
        self.assertEqual(res["lenAfterReloadKeep"], res["lenBefore"])
        # the export ends one bar after the last clip that sounds: the cut clip, kept aside for Undo, does not make it longer
        self.assertEqual((res["exportEndBefore"], res["exportEndAfter"]), (20 * 24000, 16 * 24000))
        # Without explicit end_samples, session_export_mix is bounded to non-holding song end (12 beats = 288000 samples)
        self.assertIsNotNone(res["directMixCall"]["args"].get("end_samples"))
        self.assertEqual(res["directMixCall"]["args"]["end_samples"], 12 * 24000)

    def test_a_loop_switched_on_while_stopped_stays_on_when_the_tracks_are_read_again(self):
        res = _exec_live(r"""
const eng = makeRpcLiveEngine([
  { regionId: 'r1', trackId: 't1', name: 'Beat', type: 'audio', sourceName: 'beat.wav', startSample: 0, lengthSamples: 96000, sourceOffset: 0 },
]);
await HX.loadFromEngine();
const fresh = HX.S.session.loop.on;
HX.S.session.loop.on = true;
await HX.reloadKeepingHistory();
const kept = HX.S.session.loop.on;
HX.S.session.loop.on = false;
await HX.reloadKeepingHistory();
console.log(JSON.stringify({ fresh, kept, off: HX.S.session.loop.on }));
""")
        self.assertEqual(res, {"fresh": False, "kept": True, "off": False})

    def test_r_b3_3_followup_without_region_mute_parks_nothing_audible(self):
        res = _exec_live(r"""
const spb = 24000;
const eng = makeRpcLiveEngine([
  { regionId: 'r1', trackId: 't1', name: 'Beat', type: 'audio', sourceName: 'beat.wav', startSample: 4 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
  { regionId: 'r2', trackId: 't1', name: 'Fill', type: 'audio', sourceName: 'fill.wav', startSample: 12 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
], {
  tools: [
    'region_remove', 'region_split', 'region_move_to_sample',
    'region_copy_to_sample', 'region_resize_samples', 'region/rename',
    'region_get_info', 'track_get_regions', 'tracks_list',
    'track_get_info', 'session_get_info', 'markers_list',
    'session_undo', 'session_redo', 'session_save',
  ],
});
await HX.loadFromEngine();
const orig = eng.getRegs();
const ok = HX.timeOps.cutTime({ start: 4, end: 8 });
await new Promise((r) => setTimeout(r, 40));
const regsAfter = eng.getRegs();
const histLen = HX.S.history.length;
const cb = HX.timeOps.clipboard;
console.log(JSON.stringify({ ok, orig, regsAfter, histLen, cb, toasts }));
""")
        self.assertFalse(res["ok"])
        self.assertEqual(res["regsAfter"], res["orig"])
        self.assertEqual(res["histLen"], 0)
        self.assertIsNone(res["cb"])
        self.assertTrue(any("region_mute" in str(m) for m in res["toasts"]))
        self.assertEqual([r for r in res["regsAfter"] if r["start"] >= 16], [])

    def test_r_b3_3_followup_clipboard_clear_and_replace_deletes_unreferenced_holds(self):
        res = _exec_live(r"""
const spb = 24000;
const eng = makeRpcLiveEngine([
  { regionId: 'r1', trackId: 't1', name: 'Beat', type: 'audio', sourceName: 'beat.wav', startSample: 4 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
  { regionId: 'r2', trackId: 't1', name: 'Fill', type: 'audio', sourceName: 'fill.wav', startSample: 12 * spb, lengthSamples: 4 * spb, sourceOffset: 0 },
]);
await HX.loadFromEngine();
const orig = eng.getRegs();

// 1. Clearing clipboard while undo history STILL references the hold keeps it so Undo still restores orig
HX.timeOps.cutTime({ start: 4, end: 8 });
await new Promise((r) => setTimeout(r, 40));
const clearWhileUndoRes = await HX.timeOps.clearClipboard();
const regsAfterClearWithUndo = eng.getRegs();
await HX.undo();
const regsAfterUndo = eng.getRegs();

// 2. Clearing clipboard once undo history no longer points to the hold removes it immediately
HX.timeOps.cutTime({ start: 4, end: 8 });
await new Promise((r) => setTimeout(r, 40));
HX.S.history = [];
HX.S.future = [];
const clearNoUndoRes = await HX.timeOps.clearClipboard();
const regsAfterClearNoUndo = eng.getRegs();

// 3. Replacing clipboard once undo history no longer points to old hold removes old hold immediately
HX.timeOps.cutTime({ start: 8, end: 12 });
await new Promise((r) => setTimeout(r, 40));
const regsBeforeReplace = eng.getRegs();
HX.S.history = [];
HX.S.future = [];
const replaceRes = await HX.timeOps.setClipboard({ dur: 2, tracks: {}, clipSources: {} });
const regsAfterReplace = eng.getRegs();

console.log(JSON.stringify({
  orig, clearWhileUndoRes, regsAfterClearWithUndo, regsAfterUndo,
  clearNoUndoRes, regsAfterClearNoUndo,
  regsBeforeReplace, replaceRes, regsAfterReplace,
}));
""")
        self.assertEqual(res["clearWhileUndoRes"]["removed"], [])
        self.assertEqual(len(res["clearWhileUndoRes"]["kept"]), 1)
        self.assertEqual(res["regsAfterUndo"], res["orig"])
        self.assertEqual(len(res["clearNoUndoRes"]["removed"]), 1)
        self.assertFalse(any(str(r.get("name", "")).startswith("⧗hx-hold:") for r in res["regsAfterClearNoUndo"]))
        self.assertTrue(any(str(r.get("name", "")).startswith("⧗hx-hold:") for r in res["regsBeforeReplace"]))
        self.assertEqual(len(res["replaceRes"]["removed"]), 1)
        self.assertFalse(any(str(r.get("name", "")).startswith("⧗hx-hold:") for r in res["regsAfterReplace"]))

    def test_r_b3_3_followup_python_parsers_and_cross_daw_export_exclude_holds(self):
        td = Path(tempfile.mkdtemp(prefix="hx-hold-py-"))
        try:
            sess_dir = td / "HoldDemo"
            audio_dir = sess_dir / "interchange" / "HoldDemo" / "audiofiles"
            audio_dir.mkdir(parents=True)
            sr = 48000
            t = np.arange(sr * 4) / sr
            y = np.stack([0.25 * np.sin(2 * np.pi * 220 * t)] * 2, axis=1)
            sf.write(str(audio_dir / "beat.wav"), y, sr)
            scps = 282240000
            four_s = 4 * scps
            hold_pos = 2048 * scps
            hold_len = 2 * scps
            range_end = hold_pos + hold_len
            xml_text = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<Session version="7003" name="HoldDemo" sample-rate="{sr}" id-counter="500">\n'
                f'  <TempoMap superclocks-per-second="{scps}">\n'
                '    <Tempos><Tempo sclock="0" quarters="0:0" npm="120" note-type="4" type="Constant"/></Tempos>\n'
                '    <Meters><Meter note-type="4" divisions-per-bar="4" note-value="4" sclock="0" bbt="1|1|0"/></Meters>\n'
                '  </TempoMap>\n'
                '  <Sources><Source name="beat.wav" type="audio" channel="0" origin="" id="101"/></Sources>\n'
                '  <Routes>\n'
                '    <Route id="1" name="Master" default-type="audio">\n'
                '      <PresentationInfo order="0" flags="MasterOut"/>\n'
                '      <Processor id="2" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" id="3" value="1"/></Processor>\n'
                '      <IO name="Master" direction="Output"><Port type="audio" name="Master/audio_out 1"/></IO>\n'
                '    </Route>\n'
                '    <Route id="10" name="Drums" default-type="audio" audio-playlist="20">\n'
                '      <PresentationInfo order="1" flags="AudioTrack"/>\n'
                '      <Processor id="11" name="Amp" active="1" type="amp"><Controllable name="gaincontrol" id="12" value="1"/></Processor>\n'
                '      <MuteMaster muted="0"/>\n'
                '      <IO name="Drums" direction="Output"><Port type="audio" name="Drums/audio_out 1"><Connection other="Master/audio_in 1"/></Port></IO>\n'
                '    </Route>\n'
                '  </Routes>\n'
                '  <Playlists>\n'
                '    <Playlist id="20" name="Drums.1" type="audio" orig-track-id="10">\n'
                f'      <Region name="Beat" muted="0" opaque="1" locked="0" layering-index="0" length="a{four_s}@a0" start="a0" master-source-0="101" source-0="101" id="201" channels="1"/>\n'
                f'      <Region name="⧗hx-hold:201" muted="1" opaque="1" locked="0" layering-index="0" length="a{hold_len}@a{hold_pos}" start="a0" master-source-0="101" source-0="101" id="202" channels="1"/>\n'
                '    </Playlist>\n'
                '  </Playlists>\n'
                '  <Locations>\n'
                f'    <Location id="300" name="session" start="a0" end="a{range_end}" flags="IsSessionRange" locked="0" timestamp="0" cue="0"/>\n'
                '  </Locations>\n'
                '</Session>\n'
            )
            sess_path = sess_dir / "HoldDemo.ardour"
            sess_path.write_text(xml_text, encoding="utf-8")

            proj = ardour.read(sess_path)
            drums = next(tr for tr in proj.tracks if tr.name == "Drums")
            self.assertEqual([c.name for c in drums.clips], ["Beat"])
            self.assertAlmostEqual(proj.end(), 4.0, places=3)
            self.assertEqual(ardour.session_end_samples(sess_path), 4 * sr)

            info = stem_import._parse_session_info(sess_path)
            self.assertEqual(info["end_samples"], 4 * sr)

            dp_out = td / "out.dawproject"
            rpp_out = td / "out.rpp"
            export_project.export_session(sess_path, dp_out)
            with zipfile.ZipFile(dp_out) as zf:
                dp_xml = zf.read("project.xml").decode("utf-8")
            self.assertIn('name="Beat"', dp_xml)
            self.assertNotIn("⧗hx-hold:", dp_xml)

            export_project.export_session(sess_path, rpp_out)
            rpp_txt = rpp_out.read_text(encoding="utf-8")
            self.assertIn("Beat", rpp_txt)
            self.assertNotIn("⧗hx-hold:", rpp_txt)

            sc_tracks, _, _ = daw_scenes._arrangement_tracks(sess_path, None, 120.0)
            self.assertEqual([[c["name"] for c in tr["clips"]] for tr in sc_tracks], [["Beat"]])

            class _FakeEng:
                def tools(self):
                    return [{"name": "session_export_mix", "inputSchema": {"properties": {
                        "path": {"type": "string"}, "start_samples": {"type": "integer"}, "end_samples": {"type": "integer"}, "bit_depth": {"type": "integer"},
                    }}}]

            mix_args = dawreview._export_mix_args(_FakeEng(), td / "mix.wav", session=sess_path)
            self.assertEqual(mix_args.get("start_samples"), 0)
            self.assertEqual(mix_args.get("end_samples"), 4 * sr)
        finally:
            shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
