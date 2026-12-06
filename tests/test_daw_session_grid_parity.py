"""Session View grid parity tests (Ableton Live 12 parity):
1. Non-crushing clip properties (docked in bottom Clip View) + HX.findClip('cue:...') support.
2. Click clip name selects without launching; launch triangle launches; Arrow keys & Enter work after mouse click.
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js"
CSS = ROOT / "hypnomix" / "app" / "daw" / "css" / "app.css"


def run_node(case, body):
    node = shutil.which("node")
    if not node:
        case.skipTest("node not on PATH")
    proc = subprocess.run(
        [node, "-e", body, str(JS / "store.js"), str(JS / "cues.js"), str(JS / "clips.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=20,
    )
    case.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
    return json.loads(proc.stdout.strip().splitlines()[-1])


BASE_DOM = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

class El {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.dataset = {};
    this.style = { setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; }, getPropertyValue(k) { return this[k] || ''; } };
    this.attrs = {};
    this.listeners = {};
    this.hidden = false;
    this.value = '';
    this.checked = false;
    this.selected = false;
    this.tabIndex = -1;
    this.draggable = false;
    this._text = '';
    const classes = new Set();
    this._classes = classes;
    this.classList = {
      add: (...cs) => cs.forEach((c) => c && classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, on) => (on === undefined ? (classes.has(c) ? (classes.delete(c), false) : (classes.add(c), true)) : (on ? (classes.add(c), true) : (classes.delete(c), false))),
      contains: (c) => classes.has(c),
    };
  }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v); }
  get innerHTML() { return ''; }
  set innerHTML(v) { this.children.forEach((c) => { c.parentNode = null; }); this.children = []; this._text = ''; }
  get lastChild() { return this.children[this.children.length - 1] || null; }
  remove() {
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i >= 0) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }
  append(...nodes) {
    for (const n of nodes) {
      if (n == null || n === false) continue;
      if (Array.isArray(n)) { this.append(...n); continue; }
      if (typeof n === 'string' || typeof n === 'number') { this._text += String(n); continue; }
      if (n.parentNode) n.remove();
      n.parentNode = this;
      this.children.push(n);
      if (this.tagName === 'SELECT' && n.tagName === 'OPTION' && n.selected) this.value = n.value;
    }
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k === 'id') this.id = String(v);
    if (k === 'draggable') this.draggable = String(v) === 'true';
    if (k === 'tabindex') this.tabIndex = +v;
    if (k.startsWith('data-')) {
      const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      this.dataset[dk] = String(v);
    }
    if (k === 'value') this.value = String(v);
  }
  getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; }
  addEventListener(ev, fn) { (this.listeners[ev] || (this.listeners[ev] = [])).push(fn); }
  dispatch(ev, extra) {
    let stopped = false, immStopped = false;
    const e = Object.assign({
      target: this,
      type: ev,
      defaultPrevented: false,
      preventDefault() { this.defaultPrevented = true; },
      stopPropagation() { stopped = true; },
      stopImmediatePropagation() { stopped = true; immStopped = true; },
    }, extra || {});
    for (let cur = this; cur && !stopped; cur = cur.parentNode) {
      for (const fn of (cur.listeners[ev] || [])) {
        fn(e);
        if (immStopped) break;
      }
    }
    if (!stopped && docListeners[ev]) {
      for (const fn of docListeners[ev]) {
        fn(e);
        if (immStopped) break;
      }
    }
    return e;
  }
  click(extra) { return this.dispatch('click', extra); }
  focus() { document.activeElement = this; this.dispatch('focusin', {}); }
  scrollIntoView() {}
  contains(node) {
    let cur = node;
    while (cur) { if (cur === this) return true; cur = cur.parentNode; }
    return false;
  }
  closest(sel) {
    const parts = sel.split(',').map((s) => s.trim());
    let cur = this;
    while (cur) {
      for (const p of parts) {
        if (p.startsWith('.') && cur.classList.contains(p.slice(1))) return cur;
        if (p.startsWith('#') && cur.id === p.slice(1)) return cur;
        if (cur.tagName === p.toUpperCase()) return cur;
      }
      cur = cur.parentNode;
    }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const match = (el) => {
      const ds = sel.match(/^\[data-([a-z0-9-]+)="([^"]+)"\]$/);
      if (ds) {
        const dk = ds[1].replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        return el.getAttribute('data-' + ds[1]) === ds[2] || el.dataset[dk] === ds[2];
      }
      if (sel.startsWith('#')) return el.id === sel.slice(1);
      if (sel.startsWith('.')) {
        const clss = sel.slice(1).split('.');
        return clss.every((c) => el.classList.contains(c));
      }
      return el.tagName === sel.toUpperCase();
    };
    const walk = (el) => {
      for (const c of el.children) { if (match(c)) out.push(c); walk(c); }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

const docListeners = {};
const viewSession = new El('section'); viewSession.id = 'viewSession';
const devices = new El('section'); devices.id = 'devices';
const devChain = new El('div'); devChain.classList.add('dev-chain');
devices.append(devChain);

const document = {
  activeElement: null,
  body: new El('body'),
  createElement: (tag) => new El(tag),
  createDocumentFragment: () => new El('#fragment'),
  addEventListener: (ev, fn) => { (docListeners[ev] || (docListeners[ev] = [])).push(fn); },
  querySelector: (sel) => {
    if (sel === '#viewSession') return viewSession;
    if (sel === '#devices') return devices;
    return null;
  },
  getElementById: (id) => (id === 'viewSession' ? viewSession : id === 'devices' ? devices : null),
};
document.body.append(viewSession, devices);

const listeners = {};
const mcpCalls = [];
const toasts = [];
let keyboardMode = false;

const HX = {
  $: (sel, root) => (root ? root.querySelector(sel) : document.querySelector(sel)),
  $$: (sel, root) => (root ? root.querySelectorAll(sel) : []),
  h(spec, attrs, ...children) {
    const m = spec.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    const el = new El((m && m[1]) || 'div');
    if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => { if (t === '.') el.classList.add(n); else el.id = n; });
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v == null || v === false) continue;
        if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : v);
      }
    }
    el.append(...children);
    return el;
  },
  on(ev, fn) { (listeners[ev] || (listeners[ev] = [])).push(fn); },
  emit(ev, data) { for (const fn of (listeners[ev] || [])) fn(data); },
  onFrame() {},
  clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
  bindDrag() {},
  dragY() {},
  markHeld() {},
  fmtDb: (v) => String(v),
  fmtPan: (v) => String(v),
  dbToPos: () => 0.75,
  posToDb: () => 0,
  watchVisible() {},
  drawMeterIfChanged() {},
  fitCanvas: () => ({}),
  toast(m) { toasts.push(m); },
  log() {},
  keyboardFocus: () => keyboardMode,
  modalOpen: () => false,
  editBlocked: () => '',
  mcp: {
    connected: true,
    tools: ['cue_list', 'cue_launch', 'cue_stop', 'scene_launch', 'cue_set_clip', 'cue_set_props', 'scene/rename'],
    has(name) { return this.tools.includes(name); },
    async call(name, args) {
      mcpCalls.push({ name, args });
      return { ok: true };
    },
  },
};

const ctx = {
  window: null,
  HX,
  document,
  performance: { now: () => 1000 },
  setTimeout: () => 1,
  clearTimeout: () => {},
  requestAnimationFrame: () => 0,
  Promise,
  WeakMap, Set, Map, Array, Object, Number, String, Boolean, Math, Date, JSON,
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), ctx);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), ctx);
"""


class TestSessionClipViewAndSelection(unittest.TestCase):
    def test_find_clip_resolves_cue_ids_and_routes_clip_gain(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  HX.S.session = {
    name: 'Test', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: '312', name: 'Guitar 1', kind: 'audio', color: '#6b9', real: true, clips: [{ id: 'reg1', name: 'Gtr Riff', kind: 'audio', start: 0, len: 16, peaks: [0.2, 0.8] }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: '130', name: 'Drums', kind: 'midi', color: '#c87', real: true, clips: [{ id: 'regm1', name: 'Drum Beat', kind: 'midi', start: 0, len: 8, notes: [{ pitch: 36, start: 0, len: 0.5 }] }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.tracks = {
    '312': { playingSlot: -1, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Gtr Loop', regionId: 'reg1', gainDb: -2.0, beats: 16, launchStyle: 'retrigger', quantize: 'bar', followAction: 'again', state: 'stopped' } } },
    '130': { playingSlot: -1, dataType: 'midi', slots: { 0: { slot: 0, empty: false, name: 'Drums 1', regionId: 'regm1', gainDb: 0, state: 'stopped' } } },
  };
  const a = HX.findClip('cue:312:0');
  const m = HX.findClip('cue:130:0');
  const miss = HX.findClip('cue:312:5');
  mcpCalls.length = 0;
  await HX.edit({ trackId: '312', param: 'clipGain', key: 'cue:312:0' }, -4.5, 'Cue gain');
  console.log(JSON.stringify({
    audio: a && { tid: a.track.id, id: a.clip.id, isCue: a.clip.isCue, slotIdx: a.clip.slotIdx, kind: a.clip.kind, name: a.clip.name, len: a.clip.len, gainDb: a.clip.gainDb, hasPeaks: Array.isArray(a.clip.peaks), real: a.clip.real, mode: a.clip.launch.mode },
    midi: m && { tid: m.track.id, kind: m.clip.kind, notesLen: m.clip.notes.length, len: m.clip.len },
    miss,
    gainCalls: mcpCalls.filter((c) => c.name === 'cue_set_props'),
  }));
})();
""")
        self.assertEqual(out["audio"]["tid"], "312")
        self.assertEqual(out["audio"]["id"], "cue:312:0")
        self.assertTrue(out["audio"]["isCue"])
        self.assertEqual(out["audio"]["slotIdx"], 0)
        self.assertEqual(out["audio"]["kind"], "audio")
        self.assertEqual(out["audio"]["name"], "Gtr Loop")
        self.assertEqual(out["audio"]["len"], 16)
        self.assertEqual(out["audio"]["gainDb"], -2.0)
        self.assertTrue(out["audio"]["hasPeaks"])
        self.assertFalse(out["audio"]["real"])
        self.assertEqual(out["audio"]["mode"], "trigger")
        self.assertEqual(out["midi"]["kind"], "midi")
        self.assertEqual(out["midi"]["notesLen"], 1)
        self.assertEqual(out["midi"]["len"], 8)
        self.assertIsNone(out["miss"])
        self.assertEqual(out["gainCalls"], [{"name": "cue_set_props", "args": {"track_id": "312", "slot": 0, "gain_db": -4.5}}])

    def test_click_name_selects_and_docks_props_in_clip_view_while_triangle_launches_and_keys_work_after_mouse(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  HX.S.ui.view = 'session';
  HX.S.ui.bottom = 'devices';
  HX.S.session = {
    name: 'Test', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 't1', name: 'Drums', kind: 'audio', color: '#c8b37c', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 't2', name: 'Bass', kind: 'audio', color: '#7cc8b3', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 4;
  HX.cues.tracks = {
    t1: { playingSlot: -1, dataType: 'audio', slots: {
      0: { slot: 0, empty: false, name: 'Kick A', regionId: 'r1', state: 'stopped', launchStyle: 'retrigger', quantize: 'bar', followAction: 'again' },
      1: { slot: 1, empty: false, name: 'Kick B', regionId: 'r2', state: 'stopped', launchStyle: 'retrigger', quantize: 'bar', followAction: 'again' },
    } },
    t2: { playingSlot: -1, dataType: 'audio', slots: {
      0: { slot: 0, empty: false, name: 'Bass A', regionId: 'r3', state: 'stopped', launchStyle: 'retrigger', quantize: 'bar', followAction: 'again' },
    } },
  };
  HX.mountSession();
  const s0 = viewSession.querySelector('[data-key="t1:0"]');
  const nameEl = s0.querySelector('.slot-name');
  const triBtn = s0.querySelector('.slot-launch');

  /* 1. Click clip NAME: selects clip, switches bottom to Clip View, docks .cue-props in #devices .dev-chain, NEVER launches */
  mcpCalls.length = 0;
  nameEl.click();
  await Promise.resolve();
  const launchesAfterName = mcpCalls.filter((c) => c.name === 'cue_launch').length;
  const propsInViewSession = !!viewSession.querySelector('.cue-props');
  const propsInDevChain = !!devChain.querySelector('.cue-props');
  const bottomAfterName = HX.S.ui.bottom;
  const clipIdAfterName = HX.S.ui.clipId;

  /* 2. After mouse click (keyboardMode === false), ArrowDown moves to t1:1 and Enter launches t1:1; Space does NOT launch */
  keyboardMode = false;
  mcpCalls.length = 0;
  const arrowEv = document.activeElement.dispatch('keydown', { key: 'ArrowDown' });
  const keyAfterArrow = document.activeElement.dataset.key;
  const clipAfterArrow = HX.S.ui.clipId;
  const spaceEv = document.activeElement.dispatch('keydown', { key: ' ' });
  const launchesAfterMouseSpace = mcpCalls.filter((c) => c.name === 'cue_launch').length;
  const enterEv = document.activeElement.dispatch('keydown', { key: 'Enter' });
  await Promise.resolve();
  const launchesAfterEnter = mcpCalls.filter((c) => c.name === 'cue_launch').map((c) => c.args);

  /* 3. Clicking the launch triangle directly launches t1:0 */
  mcpCalls.length = 0;
  triBtn.click();
  await Promise.resolve();
  const launchesAfterTri = mcpCalls.filter((c) => c.name === 'cue_launch').map((c) => c.args);

  console.log(JSON.stringify({
    launchesAfterName,
    propsInViewSession,
    propsInDevChain,
    bottomAfterName,
    clipIdAfterName,
    arrowPrevented: arrowEv.defaultPrevented,
    keyAfterArrow,
    clipAfterArrow,
    spacePrevented: spaceEv.defaultPrevented,
    launchesAfterMouseSpace,
    enterPrevented: enterEv.defaultPrevented,
    launchesAfterEnter,
    launchesAfterTri,
  }));
})();
""")
        self.assertEqual(out["launchesAfterName"], 0, "Clicking clip name must NOT launch")
        self.assertFalse(out["propsInViewSession"], ".cue-props must NOT sit inline inside #viewSession when #devices exists")
        self.assertTrue(out["propsInDevChain"], ".cue-props must dock inside bottom Clip View (.dev-chain)")
        self.assertEqual(out["bottomAfterName"], "clip")
        self.assertEqual(out["clipIdAfterName"], "cue:t1:0")
        self.assertTrue(out["arrowPrevented"])
        self.assertEqual(out["keyAfterArrow"], "t1:1")
        self.assertEqual(out["clipAfterArrow"], "cue:t1:1")
        self.assertFalse(out["spacePrevented"], "Space after mouse click still passes through to transport")
        self.assertEqual(out["launchesAfterMouseSpace"], 0)
        self.assertTrue(out["enterPrevented"])
        self.assertEqual(out["launchesAfterEnter"], [{"track_id": "t1", "slot": 1}])
        self.assertEqual(out["launchesAfterTri"], [{"track_id": "t1", "slot": 0}])

    def test_css_prevents_grid_crushing_and_supports_responsive_viewports(self):
        css = CSS.read_text(encoding="utf-8")
        self.assertRegex(css, r"\.sg-scroll\s*\{[^}]*min-height:\s*120px")
        self.assertRegex(css, r"\.view-session\s*>\s*\.cue-props\s*\{[^}]*position:\s*absolute")
        self.assertRegex(css, r"\.dev-chain\s+\.cue-props\.cue-props-docked\s*\{")
        self.assertIn("@media (max-height: 760px)", css)
        self.assertIn("@media (max-width: 600px)", css)


if __name__ == "__main__":
    unittest.main()
