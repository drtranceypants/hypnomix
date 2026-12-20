"""Unit tests for Ableton Live 12 parity: MIDI Quantise (⌘U) and Draw Mode (B)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
JS_DIR = ROOT / "js"
REPO_ROOT = ROOT.parents[2]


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
        raise AssertionError(
            f"node exited {proc.returncode}:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout)


_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

const JS_DIR = __JS_DIR__;

function makeCtx2d() {
  return {
    fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textBaseline: '',
    clearRect() {}, fillRect() {}, strokeRect() {}, beginPath() {}, moveTo() {}, lineTo() {},
    stroke() {}, fill() {}, fillText() {}, save() {}, restore() {}, setLineDash() {}, scale() {},
    setTransform() {}, arc() {}, closePath() {},
  };
}

function makeEl(tag) {
  const el = {
    nodeType: 1,
    tagName: String(tag || 'div').toUpperCase(),
    id: '',
    hidden: false,
    disabled: false,
    tabIndex: 0,
    value: '',
    textContent: '',
    innerHTML: '',
    isContentEditable: false,
    isConnected: true,
    dataset: {},
    style: { setProperty(k, v) { this[k] = v; } },
    attrs: {},
    children: [],
    parentElement: null,
    parentNode: null,
    _listeners: {},
    classList: {
      _set: new Set(),
      add(...cs) { cs.forEach((c) => this._set.add(c)); },
      remove(...cs) { cs.forEach((c) => this._set.delete(c)); },
      toggle(c, f) {
        if (f === undefined) {
          if (this._set.has(c)) { this._set.delete(c); return false; }
          this._set.add(c); return true;
        }
        if (f) this._set.add(c); else this._set.delete(c);
        return !!f;
      },
      contains(c) { return this._set.has(c); },
    },
    setAttribute(k, v) {
      this.attrs[k] = String(v);
      if (k === 'id') this.id = String(v);
      if (k === 'value') this.value = String(v);
    },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    append(...nodes) {
      for (const n of nodes) {
        if (n == null || n === false) continue;
        const child = (n && n.nodeType) ? n : { nodeType: 3, textContent: String(n), parentNode: this, parentElement: this };
        child.parentNode = this;
        child.parentElement = this;
        this.children.push(child);
      }
    },
    replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
    remove() {
      if (this.parentNode && this.parentNode.children) {
        const i = this.parentNode.children.indexOf(this);
        if (i >= 0) this.parentNode.children.splice(i, 1);
      }
      this.parentNode = null;
      this.parentElement = null;
    },
    addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
    removeEventListener(ev, fn) { if (this._listeners[ev]) this._listeners[ev] = this._listeners[ev].filter((f) => f !== fn); },
    dispatch(ev, e) {
      e = Object.assign({
        type: ev, target: this, button: 0, pointerId: 1,
        defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this._stopped = true; },
      }, e || {});
      for (const fn of (this._listeners[ev] || []).slice()) fn(e);
      if (ev === 'click' && typeof this.onclick === 'function') this.onclick(e);
      return e;
    },
    setPointerCapture() {},
    getBoundingClientRect() { return { left: 0, top: 0, width: 640, height: 320, right: 640, bottom: 320 }; },
    getContext() { return makeCtx2d(); },
    focus() { document.activeElement = this; },
    contains(other) {
      let cur = other;
      while (cur) { if (cur === this) return true; cur = cur.parentNode; }
      return false;
    },
    closest() { return null; },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const visit = (n) => {
        if (!n || n.nodeType !== 1) return;
        const cls = sel.startsWith('.') ? sel.slice(1) : null;
        const id = sel.startsWith('#') ? sel.slice(1) : null;
        if ((cls && n.classList.contains(cls)) || (id && n.id === id) || (!cls && !id && n.tagName === sel.toUpperCase())) {
          out.push(n);
        }
        (n.children || []).forEach(visit);
      };
      (this.children || []).forEach(visit);
      return out;
    },
  };
  return el;
}

const docListeners = [];
const byId = {};
const body = makeEl('body');
const document = {
  body,
  documentElement: makeEl('html'),
  activeElement: body,
  createElement: (t) => makeEl(t),
  createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
  getElementById: (id) => byId[id] || null,
  querySelector: (sel) => (sel.startsWith('#') ? byId[sel.slice(1)] || null : body.querySelector(sel)),
  querySelectorAll: (sel) => body.querySelectorAll(sel),
  addEventListener(ev, fn, cap) { docListeners.push({ ev, fn, cap: !!cap }); },
  removeEventListener(ev, fn) {
    for (let i = docListeners.length - 1; i >= 0; i--) {
      if (docListeners[i].ev === ev && docListeners[i].fn === fn) docListeners.splice(i, 1);
    }
  },
  dispatch(ev, e) {
    e = Object.assign({
      type: ev, target: document.activeElement || body,
      defaultPrevented: false, _stopped: false,
      preventDefault() { this.defaultPrevented = true; },
      stopPropagation() { this._stopped = true; },
    }, e || {});
    for (const l of docListeners.filter((x) => x.ev === ev && x.cap)) {
      l.fn(e);
      if (e._stopped) return e;
    }
    for (const l of docListeners.filter((x) => x.ev === ev && !x.cap)) {
      l.fn(e);
      if (e._stopped) return e;
    }
    return e;
  },
};

const appEl = makeEl('div'); appEl.id = 'app'; byId.app = appEl;
const btnDraw = makeEl('button'); btnDraw.id = 'btnDraw'; byId.btnDraw = btnDraw;
body.append(appEl);
appEl.append(btnDraw);

const window = {
  document,
  devicePixelRatio: 1,
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {},
  getComputedStyle: () => ({ getPropertyValue: () => '#888' }),
  localStorage: { _m: {}, getItem(k) { return this._m[k] || null; }, setItem(k, v) { this._m[k] = String(v); } },
  addEventListener() {},
};
global.window = window;
global.document = document;
global.localStorage = window.localStorage;
global.requestAnimationFrame = window.requestAnimationFrame;
global.getComputedStyle = window.getComputedStyle;
global.Element = function () {};
global.Node = { ELEMENT_NODE: 1 };

function loadJs(name) {
  const code = fs.readFileSync(path.join(JS_DIR, name), 'utf8');
  vm.runInThisContext(code, { filename: name });
}

loadJs('util.js');
loadJs('store.js');
loadJs('mock.js');

const HX = window.HX;
const toasts = [];
HX.toast = (msg) => { toasts.push(String(msg)); };
HX.log = () => {};
HX.describeOp = () => 'edit';
HX.modalOpen = () => false;
HX.noEngineScreen = () => false;
HX.arrange = { dirty: false, snapBeats: () => 0.25 };
HX.mcp = { connected: false, call: async () => ({}) };
HX.onFrame = () => {};
HX.findClip = (id) => {
  for (const t of HX.allTracks()) {
    const c = (t.clips || []).find((x) => x.id === id);
    if (c) return { track: t, clip: c };
  }
  return null;
};

HX.drawMode = () => !!(HX.S && HX.S.ui && HX.S.ui.drawMode);
HX.setDrawMode = (on, opts) => {
  const next = !!on;
  if (HX.S && HX.S.ui) HX.S.ui.drawMode = next;
  appEl.classList.toggle('draw-mode', next);
  btnDraw.classList.toggle('on', next);
  btnDraw.setAttribute('aria-pressed', String(next));
  HX.emit('drawMode', next);
  if (!opts || !opts.quiet) HX.toast('Draw mode ' + (next ? 'on' : 'off'));
  return next;
};
HX.toggleDrawMode = (opts) => HX.setDrawMode(!HX.drawMode(), opts);

loadJs('pianoroll.js');
loadJs('automation.js');
loadJs('shortcuts.js');
"""


class TestDawLiveQuantiseDraw(unittest.TestCase):
    def test_quantise_all_and_selected_and_strength_and_undo(self):
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(async () => {
  HX.loadMock();
  const tracks = HX.allTracks();
  const track = tracks.find((t) => t.kind === 'midi') || tracks[0];
  const clip = {
    id: 'clip_q1', kind: 'midi', name: 'Lead', start: 0, len: 8, real: false,
    notes: [
      { noteId: 'n1', t: 0.11, len: 0.5, pitch: 60, vel: 100, channel: 1 },
      { noteId: 'n2', t: 1.38, len: 0.5, pitch: 64, vel: 95, channel: 1 },
      { noteId: 'n3', t: 2.00, len: 0.5, pitch: 67, vel: 90, channel: 1 },
    ],
  };
  track.clips = [clip];
  HX.S.ui.bottom = 'clip';
  HX.S.ui.clipId = clip.id;

  const container = makeEl('div');
  body.append(container);
  HX.pianoRoll.mount(container, track, clip);
  HX.pianoRoll.state.grid = '0.25';

  // 1) Quantise all notes (none selected) at 100%
  await HX.pianoRoll.quantiseNotes();
  const afterAll = clip.notes.map((n) => n.t);
  const toastAll = toasts[toasts.length - 1];
  const histLen1 = HX.S.history.length;

  // 2) Single undo step restores original positions
  await HX.undo();
  const afterUndo = clip.notes.map((n) => n.t);

  // 3) Quantise only selected note n1 at 50% strength
  HX.pianoRoll.state.selected = new Set(['n1']);
  await HX.pianoRoll.quantiseNotes({ strength: 0.5 });
  const afterSel50 = clip.notes.map((n) => n.t);
  const toastSel50 = toasts[toasts.length - 1];

  // 4) Cmd+U keyboard shortcut while piano roll is focused
  await HX.undo();
  HX.pianoRoll.state.selected.clear();
  HX.pianoRoll.state.root.focus();
  const ev = document.dispatch('keydown', { key: 'u', metaKey: true, ctrlKey: false, shiftKey: false, altKey: false });
  const afterCmdU = clip.notes.map((n) => n.t);

  console.log(JSON.stringify({
    afterAll, toastAll, histLen1, afterUndo, afterSel50, toastSel50,
    cmdUPrevented: ev.defaultPrevented, afterCmdU,
  }));
})();
"""
        res = _run_node(script)
        self.assertEqual(res["afterAll"], [0.0, 1.5, 2.0])
        self.assertIn("Quantised 2 notes to 1/16", res["toastAll"])
        self.assertEqual(res["histLen1"], 1)
        self.assertEqual(res["afterUndo"], [0.11, 1.38, 2.0])
        self.assertAlmostEqual(res["afterSel50"][0], 0.055, places=5)
        self.assertAlmostEqual(res["afterSel50"][1], 1.38, places=5)
        self.assertIn("50%", res["toastSel50"])
        self.assertTrue(res["cmdUPrevented"])
        self.assertEqual(res["afterCmdU"], [0.0, 1.5, 2.0])

    def test_draw_mode_pianoroll_single_click_and_automation_stroke(self):
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(async () => {
  HX.loadMock();
  const tracks = HX.allTracks();
  const track = tracks.find((t) => t.kind === 'midi') || tracks[0];
  const clip = {
    id: 'clip_d1', kind: 'midi', name: 'Keys', start: 0, len: 8, real: false,
    notes: [],
  };
  track.clips = [clip];
  HX.S.ui.bottom = 'clip';
  HX.S.ui.clipId = clip.id;

  const container = makeEl('div');
  body.append(container);
  HX.pianoRoll.mount(container, track, clip);
  const gridCv = HX.pianoRoll.state.gridCv;

  // Normal mode: plain single click on empty grid does NOT draw a note
  gridCv.dispatch('pointerdown', { clientX: 60, clientY: 120, button: 0, pointerId: 1 });
  gridCv.dispatch('pointerup', { clientX: 60, clientY: 120, button: 0, pointerId: 1 });
  const countNormal = clip.notes.length;

  // Turn Draw Mode ON: plain single click draws a note directly
  HX.toggleDrawMode();
  const drawBtnPressed = HX.pianoRoll.state.drawBtn.getAttribute('aria-pressed');
  const appHasClass = appEl.classList.contains('draw-mode');
  gridCv.dispatch('pointerdown', { clientX: 60, clientY: 120, button: 0, pointerId: 2 });
  gridCv.dispatch('pointerup', { clientX: 60, clientY: 120, button: 0, pointerId: 2 });
  const countDraw = clip.notes.length;

  // Automation lane in Draw Mode: click/drag draws smooth points in one commit
  const aTrack = tracks[0];
  HX.auto.data[aTrack.id] = {
    controls: [{ control: 'pan', name: 'Pan', min: -1, max: 1, current: 0 }],
    lanes: { pan: { state: 'play', points: [{ t: 0, v: 0 }, { t: 8, v: 0 }] } },
  };
  const lanesWrap = makeEl('div');
  const calls = [];
  const origWrite = HX.auto.write;
  HX.auto.write = (t, control, call, label) => { calls.push({ control, call, label }); return Promise.resolve(); };
  const g = {
    rect: { left: 0, top: 0 },
    B: (px) => px / 20,
    X: (b) => b * 20,
    snap: (b) => b,
    lanesWrap,
  };
  const hit = { row: { t: aTrack, control: 'pan', autoLane: true, y: 0, hgt: 60 }, beat: 1 };
  HX.auto.pointerDown({ clientX: 20, clientY: 20, button: 0, pointerId: 3 }, hit, g);
  lanesWrap.dispatch('pointermove', { clientX: 60, clientY: 15, pointerId: 3 });
  lanesWrap.dispatch('pointermove', { clientX: 100, clientY: 40, pointerId: 3 });
  lanesWrap.dispatch('pointerup', { clientX: 100, clientY: 40, pointerId: 3 });
  HX.auto.write = origWrite;

  console.log(JSON.stringify({
    countNormal, countDraw, drawBtnPressed, appHasClass,
    autoCalls: calls.length,
    autoPointCount: calls[0] ? calls[0].call.args.points.length : 0,
    autoTool: calls[0] ? calls[0].call.tool : null,
  }));
})();
"""
        res = _run_node(script)
        self.assertEqual(res["countNormal"], 0)
        self.assertEqual(res["countDraw"], 1)
        self.assertEqual(res["drawBtnPressed"], "true")
        self.assertTrue(res["appHasClass"])
        self.assertEqual(res["autoCalls"], 1)
        self.assertGreaterEqual(res["autoPointCount"], 2)
        self.assertEqual(res["autoTool"], "automation_write")

    def test_shortcuts_html_and_docs_updated(self):
        shortcuts_src = (JS_DIR / "shortcuts.js").read_text(encoding="utf-8")
        self.assertIn("Quantise notes to grid", shortcuts_src)
        self.assertIn("Mod+U", shortcuts_src)
        self.assertIn("Draw mode (Piano roll & automation)", shortcuts_src)

        index_html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="btnDraw"', index_html)

        app_js = (JS_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn("S.ui.view !== 'review'", app_js)
        self.assertIn("HX.toggleDrawMode()", app_js)

        wiki_html = (REPO_ROOT / "hypnomix/app/wiki/articles/18-daw.html").read_text(encoding="utf-8")
        self.assertIn("⌘U", wiki_html)
        self.assertIn("Draw mode", wiki_html)

        app_md = (REPO_ROOT / "docs/APP.md").read_text(encoding="utf-8")
        self.assertIn("`⌘U`", app_md)
        self.assertIn("Draw mode", app_md)

    def test_sm08_quantise_in_grid_auto_uses_pianoroll_zoom(self):
        """SM-08: Quantise in Grid: Auto uses Piano Roll zoom instead of Arrange S.ui.zoom."""
        script = _HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + r"""
(async () => {
  HX.loadMock();
  const tracks = HX.allTracks();
  const track = tracks.find((t) => t.kind === 'midi') || tracks[0];
  const clip = {
    id: 'clip_sm08', kind: 'midi', name: 'Lead', start: 0, len: 8, real: false,
    notes: [
      { noteId: 'n1', t: 0.74, len: 0.5, pitch: 60, vel: 100, channel: 1 },
      { noteId: 'n2', t: 1.52, len: 0.5, pitch: 64, vel: 95, channel: 1 },
    ],
  };
  track.clips = [clip];
  HX.S.ui.bottom = 'clip';
  HX.S.ui.clipId = clip.id;
  HX.S.ui.grid = 'adaptive';
  HX.S.ui.zoom = 4;  // Arrange zoom very far out (4 beats if wrongly used)
  HX.arrange = { dirty: false, snapBeats: (z) => { const v = z == null ? HX.S.ui.zoom : z; return v < 5 ? 4 : v < 16 ? 1 : 0.25; } };

  const container = makeEl('div');
  body.append(container);
  HX.pianoRoll.mount(container, track, clip);
  HX.pianoRoll.state.grid = 'auto';
  HX.pianoRoll.state.zoom = 48;

  await HX.pianoRoll.quantiseNotes();
  console.log(JSON.stringify({
    gridStep: HX.pianoRoll.pageGridBeats(),
    quantised: clip.notes.map((n) => n.t),
    toast: toasts[toasts.length - 1],
  }));
})();
"""
        res = _run_node(script)
        self.assertEqual(res["gridStep"], 0.25)
        self.assertEqual(res["quantised"], [0.75, 1.5])
        self.assertIn("1/16", res["toast"])


if __name__ == "__main__":
    unittest.main()
