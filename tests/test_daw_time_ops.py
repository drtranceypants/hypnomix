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


if __name__ == "__main__":
    unittest.main()
