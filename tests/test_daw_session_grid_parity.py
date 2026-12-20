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
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js"
CSS = ROOT / "hypnomix" / "app" / "daw" / "css" / "app.css"


def run_node(case, body):
    node = shutil.which("node")
    if not node:
        case.skipTest("node not on PATH")
    proc = subprocess.run(
        [node, "-e", body, str(JS / "store.js"), str(JS / "cues.js"), str(JS / "clips.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20),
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
  _frameFns: [],
  onFrame(fn) { this._frameFns.push(fn); },
  tickFrame(beat) { this._frameFns.forEach((f) => f(beat)); },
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

const storageData = {};
const localStorage = {
  getItem(k) { return Object.prototype.hasOwnProperty.call(storageData, k) ? storageData[k] : null; },
  setItem(k, v) { storageData[k] = String(v); },
  removeItem(k) { delete storageData[k]; },
  clear() { Object.keys(storageData).forEach((k) => { delete storageData[k]; }); },
};

const ctx = {
  window: null,
  HX,
  document,
  localStorage,
  performance: { now: () => Date.now() },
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

  /* 1. Click clip NAME: selects clip, switches bottom to Clip View, docks .cue-props in #devices .cue-props-host (sibling of .dev-chain), NEVER launches */
  mcpCalls.length = 0;
  nameEl.click();
  await Promise.resolve();
  const launchesAfterName = mcpCalls.filter((c) => c.name === 'cue_launch').length;
  const propsInViewSession = !!viewSession.querySelector('.cue-props');
  const propsInDevChain = !!devChain.querySelector('.cue-props');
  const propsInDevicesHost = !!(devices.querySelector('.cue-props-host') && devices.querySelector('.cue-props-host').querySelector('.cue-props'));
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
    propsInDevicesHost,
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
        self.assertFalse(out["propsInDevChain"], ".cue-props must NOT live inside .dev-chain (devices.js clears .dev-chain)")
        self.assertTrue(out["propsInDevicesHost"], ".cue-props must dock inside sibling #devices > .cue-props-host")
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
        self.assertRegex(css, r"\.cue-props-host\s*>\s*\.cue-props\.cue-props-docked\s*\{")
        self.assertIn("@media (max-height: 760px)", css)
        self.assertIn("@media (max-width: 600px)", css)


class TestSessionPlaybackVisualsAndTrackStatus(unittest.TestCase):
    def test_audio_midi_group_headers_status_and_queued_states(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'Test', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 'g1', name: 'Guitars', kind: 'bus', isGroup: true, color: '#aa6', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 'a1', name: 'Guitar 1', kind: 'audio', color: '#6b9', real: true, clips: [{ id: 'ra1', len: 16 }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 'm1', name: 'Drums', kind: 'midi', color: '#c87', real: true, arm: true, clips: [{ id: 'rm1', len: 8 }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 'o1', name: 'Vox Shot', kind: 'audio', color: '#a7c', real: true, clips: [{ id: 'ro1', len: 8 }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  const grp = { busId: 'g1', name: 'Guitars', folded: false, members: [{ trackId: 'a1' }] };
  HX.groups = { ofBus: (t) => (t && t.id === 'g1' ? grp : null), ofMember: (t) => (t && t.id === 'a1' ? grp : null), hidden: () => false };
  ctx.performance.now = () => 1000;
  HX.cues.rows = 4;
  HX.cues.rolling = true;
  HX.cues.at = 1000;
  HX.cues.tracks = {
    g1: { playingSlot: -1, dataType: 'audio', slots: {} },
    a1: { playingSlot: 0, dataType: 'audio', slots: {
      0: { slot: 0, empty: false, name: 'Gtr Loop', regionId: 'ra1', state: 'running', positionFraction: 0.25, lengthSeconds: 8, beats: 16, launchStyle: 'oneshot', followAction: 'again' },
      1: { slot: 1, empty: false, name: 'Gtr Next', regionId: 'ra2', state: 'waiting_to_start', queued: true, launchStyle: 'oneshot', followAction: 'again' },
    } },
    m1: { playingSlot: 0, dataType: 'midi', slots: {
      /* MIDI slot intentionally omits lengthSeconds to verify fallback progress animation! */
      0: { slot: 0, empty: false, name: 'Drum Beat', regionId: 'rm1', state: 'running', positionFraction: 0.4, launchStyle: 'oneshot', followAction: 'again' },
    } },
    o1: { playingSlot: 0, dataType: 'audio', slots: {
      0: { slot: 0, empty: false, name: 'Vox Hit', regionId: 'ro1', state: 'waiting_to_stop', positionFraction: 0.5, lengthSeconds: 4, beats: 8, launchStyle: 'oneshot', followAction: 'stop' },
    } },
  };
  HX.mountSession();
  HX.renameScene(0, 'Chorus 128 BPM 4/4');
  HX.tickFrame(1);

  const colG = viewSession.querySelector('[data-tid="g1"]');
  const colA = viewSession.querySelector('[data-tid="a1"]');
  const colM = viewSession.querySelector('[data-tid="m1"]');
  const colO = viewSession.querySelector('[data-tid="o1"]');
  const grpSlot0 = viewSession.querySelector('[data-key="g1:0"]');
  const audioSlot0 = viewSession.querySelector('[data-key="a1:0"]');
  const audioSlot1 = viewSession.querySelector('[data-key="a1:1"]');
  const midiSlot0 = viewSession.querySelector('[data-key="m1:0"]');
  const midiEmpty1 = viewSession.querySelector('[data-key="m1:1"]');
  const stG = viewSession.querySelector('[data-key="stop:g1"]');
  const stA = viewSession.querySelector('[data-key="stop:a1"]');
  const stM = viewSession.querySelector('[data-key="stop:m1"]');
  const stO = viewSession.querySelector('[data-key="stop:o1"]');
  const stAll = viewSession.querySelector('[data-key="stop:all"]');
  const scn0 = viewSession.querySelector('[data-key="scene:0"]');
  const scn1 = viewSession.querySelector('[data-key="scene:1"]');

  console.log(JSON.stringify({
    headersPlaying: [colG.classList.contains('playing'), colA.classList.contains('playing'), colM.classList.contains('playing'), colO.classList.contains('playing')],
    grpSlotPlaying: grpSlot0.classList.contains('playing'),
    grpSlotProg: grpSlot0.querySelector('.prog').style.width,
    audioPlaying: audioSlot0.classList.contains('playing'),
    audioHasFollow: audioSlot0.classList.contains('has-follow'),
    audioProg: audioSlot0.querySelector('.prog').style.width,
    audioQueued: audioSlot1.classList.contains('queued'),
    midiPlaying: midiSlot0.classList.contains('playing'),
    midiProg: midiSlot0.querySelector('.prog').style.width,
    midiEmptyArmed: midiEmpty1.classList.contains('armed'),
    statusAudio: { playing: stA.classList.contains('playing'), mode: stA.querySelector('.tstat-info').dataset.mode, cnt: stA.querySelector('.tstat-cnt').textContent, len: stA.querySelector('.tstat-len').textContent, pieDeg: stA.querySelector('.tstat-pie').style['--pie-deg'] },
    statusMidi: { playing: stM.classList.contains('playing'), mode: stM.querySelector('.tstat-info').dataset.mode, len: stM.querySelector('.tstat-len').textContent, pieDeg: stM.querySelector('.tstat-pie').style['--pie-deg'] },
    statusOneShot: { playing: stO.classList.contains('playing'), queuedStop: stO.classList.contains('queued-stop'), mode: stO.querySelector('.tstat-info').dataset.mode, barW: stO.querySelector('.tstat-bar-fill').style.width, rem: stO.querySelector('.tstat-rem').textContent },
    statusGroup: { playing: stG.classList.contains('playing'), mode: stG.querySelector('.tstat-info').dataset.mode, pieDeg: stG.querySelector('.tstat-pie').style['--pie-deg'] },
    stopAllBadge: stAll.querySelector('.tstat-all-cnt').textContent,
    scn0Flags: { playing: scn0.classList.contains('playing'), hasTempo: scn0.classList.contains('has-tempo') },
    scn1Queued: scn1.classList.contains('queued'),
  }));
})();
""")
        self.assertEqual(out["headersPlaying"], [True, True, True, True], "Every playing track header (audio, MIDI, one-shot, group) must light up")
        self.assertTrue(out["grpSlotPlaying"], "Group slot must light up when child plays")
        self.assertEqual(out["grpSlotProg"], "25.00%")
        self.assertTrue(out["audioPlaying"])
        self.assertTrue(out["audioHasFollow"])
        self.assertEqual(out["audioProg"], "25.00%")
        self.assertTrue(out["audioQueued"])
        self.assertTrue(out["midiPlaying"])
        self.assertEqual(out["midiProg"], "40.00%", "MIDI clip progress must animate even without lengthSeconds")
        self.assertTrue(out["midiEmptyArmed"], "Armed track empty slot must show Clip Record state")
        self.assertEqual(out["statusAudio"], {"playing": True, "mode": "loop", "cnt": "1", "len": "16", "pieDeg": "90.0deg"})
        self.assertEqual(out["statusMidi"]["playing"], True)
        self.assertEqual(out["statusMidi"]["mode"], "loop")
        self.assertEqual(out["statusMidi"]["len"], "8")
        self.assertEqual(out["statusMidi"]["pieDeg"], "144.0deg")
        self.assertEqual(out["statusOneShot"], {"playing": True, "queuedStop": True, "mode": "oneshot", "barW": "50.0%", "rem": "0:02"})
        self.assertEqual(out["statusGroup"], {"playing": True, "mode": "group", "pieDeg": "90.0deg"})
        self.assertEqual(out["stopAllBadge"], "3 playing")
        self.assertEqual(out["scn0Flags"], {"playing": True, "hasTempo": True})
        self.assertTrue(out["scn1Queued"])

    def test_css_playing_green_not_dark_and_queued_blinks(self):
        css = CSS.read_text(encoding="utf-8")
        self.assertNotIn("#0b2d16", css, "Old dark #0b2d16 playing triangle colour must be removed")
        self.assertRegex(css, r"\.slot\.clip\.playing \.tri\s*\{[^}]*border-left-color:\s*#38e56e[^}]*animation:\s*none")
        self.assertRegex(css, r"\.slot\.clip\.queued \.tri\s*\{[^}]*animation:\s*blink")
        self.assertRegex(css, r"\.stoprow\.queued-stop b\s*\{[^}]*animation:\s*blink")
        self.assertRegex(css, r"\.sg \.col-h\.playing\s*\{")
        self.assertRegex(css, r"\.stoprow\s*\{[^}]*position:\s*sticky[^}]*bottom:\s*0")
        self.assertRegex(css, r"\.stoprow \.tstat-pie\s*\{[^}]*conic-gradient")


class TestSessionGridEditingAndPerformance(unittest.TestCase):
    def test_drag_clips_reorder_scenes_insert_capture_context_menu_and_key0_in_engine_mode(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'Test', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 't1', name: 'Drums', kind: 'audio', color: '#c8b37c', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 't2', name: 'Bass', kind: 'audio', color: '#7cc8b3', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  let openedMenu = null;
  HX.openContextMenu = (x, y, items, label) => { openedMenu = { items: items.filter((i) => i && i.label).map((i) => i.label), label }; };
  HX.cues.rows = 8;
  HX.cues.rolling = true;
  HX.cues.tracks = {
    t1: { playingSlot: 0, dataType: 'audio', slots: {
      0: { slot: 0, empty: false, name: 'Drum A', regionId: 'r1', state: 'running', launchStyle: 'retrigger', quantize: 'bar', followAction: 'again', gainDb: -1 },
      1: { slot: 1, empty: false, name: 'Drum B', regionId: 'r2', state: 'waiting_to_start', queued: true, launchStyle: 'retrigger', quantize: 'bar', followAction: 'again' },
    } },
    t2: { playingSlot: 0, dataType: 'audio', slots: {
      0: { slot: 0, empty: false, name: 'Bass A', regionId: 'r3', state: 'running', launchStyle: 'retrigger', quantize: 'bar', followAction: 'again' },
    } },
  };
  HX.mountSession();

  /* 1. Scene header bounds (1..99 / 1,2,4,8,16) + rename persistence */
  const hOk = HX.parseSceneHeader('Fast 999 BPM 99/16');
  const hBad = HX.parseSceneHeader('Bad 120 BPM 4/32');
  mcpCalls.length = 0;
  HX.renameScene(0, 'Chorus 128 BPM 4/4');
  const renameCalls = mcpCalls.filter((c) => c.name === 'scene/rename');

  /* 2. Drag clip t1:0 -> t2:2 during playback (never stops transport) */
  const s0 = viewSession.querySelector('[data-key="t1:0"]');
  const dst = viewSession.querySelector('[data-key="t2:2"]');
  const dragStore = {};
  const dt = {
    types: ['application/x-hx-cue-slot'],
    setData: (k, v) => { dragStore[k] = v; },
    getData: (k) => dragStore[k] || '',
  };
  mcpCalls.length = 0;
  s0.dispatch('dragstart', { dataTransfer: dt });
  dst.dispatch('drop', { dataTransfer: dt, altKey: false });
  await new Promise((r) => setImmediate(r));
  const dragCalls = mcpCalls.map((c) => ({ name: c.name, args: c.args }));
  const stoppedTransport = mcpCalls.some((c) => c.name === 'transport_stop');

  /* 3. Scene right-click menu in engine mode has all required actions */
  const scn1 = viewSession.querySelector('[data-key="scene:1"]');
  scn1.dispatch('contextmenu', { clientX: 100, clientY: 100 });
  const sceneMenuLabels = openedMenu ? openedMenu.items : [];

  /* 4. Cancel queued scene launch on row 1 */
  mcpCalls.length = 0;
  await HX.cancelSceneLaunch(1);
  const cancelCalls = mcpCalls.filter((c) => c.name === 'cue_stop');

  /* 5. Insert Scene below row 0 in engine mode */
  mcpCalls.length = 0;
  const rowsBeforeInsert = viewSession.querySelectorAll('.scene').length;
  await HX.insertScene(0);
  const rowsAfterInsert = viewSession.querySelectorAll('.scene').length;

  /* 6. Capture and Insert Scene from running clips in engine mode */
  HX.cues.tracks.t2.playingSlot = 0;
  HX.cues.tracks.t2.slots[0] = { slot: 0, empty: false, name: 'Bass A', regionId: 'r3', state: 'running', launchStyle: 'retrigger', quantize: 'bar', followAction: 'again' };
  mcpCalls.length = 0;
  const capOk = await HX.captureAndInsertScene();
  const capSetClips = mcpCalls.filter((c) => c.name === 'cue_set_clip');
  const capLaunch = mcpCalls.filter((c) => c.name === 'scene_launch');

  /* 7. Drag scene 0 -> 1 to reorder */
  const scn0 = viewSession.querySelector('[data-key="scene:0"]');
  const scnTarget = viewSession.querySelector('[data-key="scene:1"]');
  const sdt = {
    types: ['application/x-hx-scene'],
    _d: {},
    setData(k, v) { this._d[k] = v; },
    getData(k) { return this._d[k] || ''; },
  };
  mcpCalls.length = 0;
  scn0.dispatch('dragstart', { dataTransfer: sdt });
  scnTarget.dispatch('drop', { dataTransfer: sdt });
  await new Promise((r) => setImmediate(r));
  const reorderRenames = mcpCalls.filter((c) => c.name === 'scene/rename').length;

  /* 8. Key 0 deactivates selected clip slot */
  HX.cues.tracks.t2.slots[0] = { slot: 0, empty: false, name: 'Bass A', regionId: 'r3', state: 'running' };
  HX.emit('cues-structure');
  const clipEl = viewSession.querySelector('[data-key="t2:0"]');
  clipEl.querySelector('.slot-name').click();
  mcpCalls.length = 0;
  clipEl.dispatch('keydown', { key: '0' });
  await new Promise((r) => setImmediate(r));
  const deactClass = viewSession.querySelector('[data-key="t2:0"]').classList.contains('deactivated');
  const deactProps = mcpCalls.filter((c) => c.name === 'cue_set_props' && c.args.cue_isolated === true);
  const deactStop = mcpCalls.filter((c) => c.name === 'cue_stop' && c.args.track_id === 't2');

  console.log(JSON.stringify({
    hOk, hBad, renameCalls,
    s0Draggable: s0.draggable,
    scnDraggable: scn0.draggable,
    dragCalls, stoppedTransport,
    sceneMenuLabels,
    cancelCount: cancelCalls.length,
    rowsBeforeInsert, rowsAfterInsert,
    capOk, capSetClipsCount: capSetClips.length, capLaunchCount: capLaunch.length,
    reorderRenames,
    deactClass, deactPropsCount: deactProps.length, deactStopCount: deactStop.length,
  }));
})();
""")
        self.assertEqual(out["hOk"], {"bpm": 999, "meter": "99/16", "num": 99, "den": 16})
        self.assertIsNone(out["hBad"]["meter"], "Denominator 32 must be rejected")
        self.assertEqual(out["renameCalls"], [{"name": "scene/rename", "args": {"index": 0, "name": "Chorus 128 BPM 4/4"}}])
        self.assertTrue(out["s0Draggable"], "Filled clip slot must be draggable")
        self.assertTrue(out["scnDraggable"], "Scene row must be draggable")
        self.assertFalse(out["stoppedTransport"], "Dragging clips during playback must NOT stop transport")
        self.assertTrue(any(c["name"] == "cue_set_clip" and c["args"].get("track_id") == "t2" and c["args"].get("slot") == 2 for c in out["dragCalls"]))
        self.assertTrue(any(c["name"] == "cue_set_clip" and c["args"].get("track_id") == "t1" and c["args"].get("slot") == 0 and c["args"].get("clear") is True for c in out["dragCalls"]))
        for req in ("Launch Scene", "Cancel Scene Launch", "Rename Scene…", "Insert Scene", "Capture and Insert Scene", "Duplicate Scene", "Delete Scene"):
            self.assertIn(req, out["sceneMenuLabels"])
        self.assertGreaterEqual(out["cancelCount"], 1)
        self.assertEqual(out["rowsAfterInsert"], out["rowsBeforeInsert"] + 1)
        self.assertTrue(out["capOk"])
        self.assertGreaterEqual(out["capSetClipsCount"], 1)
        self.assertGreaterEqual(out["capLaunchCount"], 1)
        self.assertGreaterEqual(out["reorderRenames"], 1)
        self.assertTrue(out["deactClass"])
        self.assertGreaterEqual(out["deactPropsCount"], 1)
        self.assertGreaterEqual(out["deactStopCount"], 1)

    def test_50_tracks_x_16_scenes_render_and_zero_per_frame_dom_rebuilds(self):
        best_render = float("inf")
        best_frames = float("inf")
        out = None
        for _ in range(3):
            out = run_node(self, BASE_DOM + r"""
(async () => {
  const N_TRACKS = 50, N_SCENES = 16;
  const tracks = [];
  const cueTracks = {};
  for (let ti = 0; ti < N_TRACKS; ti++) {
    const id = 't' + ti;
    tracks.push({ id, name: 'Track ' + (ti + 1), kind: ti % 5 === 0 ? 'midi' : 'audio', color: '#6b9', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} });
    const slots = {};
    for (let si = 0; si < N_SCENES; si++) {
      slots[si] = {
        slot: si, empty: false, name: 'Clip ' + (ti + 1) + '-' + (si + 1), regionId: 'r_' + ti + '_' + si,
        state: si === 0 ? 'running' : 'stopped',
        positionFraction: si === 0 ? 0.2 : 0,
        lengthSeconds: 8, beats: 16, launchStyle: 'retrigger', quantize: 'bar', followAction: 'again',
      };
    }
    cueTracks[id] = { playingSlot: 0, dataType: ti % 5 === 0 ? 'midi' : 'audio', slots };
  }
  HX.S.ui.view = 'session';
  HX.S.session = { name: 'Bench50x16', tempo: 120, sampleRate: 48000, tracks, returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} } };
  HX.cues.rows = N_SCENES;
  HX.cues.rolling = true;
  HX.cues.at = Date.now();
  HX.cues.tracks = cueTracks;

  let created = 0;
  const origCreate = document.createElement;
  document.createElement = (tag) => { created += 1; return origCreate(tag); };

  const t0 = performance.now();
  HX.mountSession();
  const renderMs = performance.now() - t0;
  const nodesOnMount = created;
  const slotCount = viewSession.querySelectorAll('.slot').length;

  /* 60 animation frames: must create ZERO DOM elements and stay fast */
  created = 0;
  const tf0 = performance.now();
  for (let f = 0; f < 60; f++) HX.tickFrame(f * 0.25);
  const sixtyFramesMs = performance.now() - tf0;
  const nodesDuring60Frames = created;

  console.log(JSON.stringify({
    slotCount,
    nodesOnMount,
    renderMs: +renderMs.toFixed(2),
    sixtyFramesMs: +sixtyFramesMs.toFixed(2),
    perFrameMs: +(sixtyFramesMs / 60).toFixed(3),
    nodesDuring60Frames,
  }));
})();
""")
            self.assertEqual(out["slotCount"], 800, "50 tracks x 16 scenes = 800 slots")
            self.assertEqual(out["nodesDuring60Frames"], 0, "onFrame must NEVER create DOM nodes")
            best_render = min(best_render, out["renderMs"])
            best_frames = min(best_frames, out["sixtyFramesMs"])
            if best_render < 500.0 and best_frames < 200.0:
                break
        self.assertLess(best_render, 500.0, f"50x16 best render took {best_render} ms")
        self.assertLess(best_frames, 200.0, f"60 frames best took {best_frames} ms")


class TestRound2PersistenceResolverAndGuards(unittest.TestCase):
    def test_cloned_region_resolver_unknown_length_dash_and_jitter_guard(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'CloneTest', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: '130', name: 'Audio 1', kind: 'audio', color: '#6b9', real: true, clips: [{ id: '154', name: 'Audio Track 1', kind: 'audio', start: 0, len: 32, peaks: [0.1, 0.9, 0.4] }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: '140', name: 'Synth', kind: 'midi', color: '#c87', real: true, clips: [{ id: '254', name: 'Pad Chord', kind: 'midi', start: 0, len: 16, notes: [{ pitch: 60, t: 0, len: 4, vel: 100 }] }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: '150', name: 'Mystery', kind: 'midi', color: '#87c', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 4;
  HX.cues.rolling = true;
  HX.cues.at = Date.now();
  /* Engine 0.5.0 clones trigger regionIds (87103 != 154, 87104 != 254) and omits lengthSeconds/beats on MIDI */
  HX.cues.tracks = {
    '130': { playingSlot: 0, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Audio Track 1.1', regionId: '87103', state: 'running', followAction: 'again', launchStyle: 'oneshot' } } },
    '140': { playingSlot: 0, dataType: 'midi', slots: { 0: { slot: 0, empty: false, name: 'Pad Chord.2', regionId: '87104', state: 'running', followAction: 'again', launchStyle: 'oneshot' } } },
    '150': { playingSlot: 0, dataType: 'midi', slots: { 0: { slot: 0, empty: false, name: 'Unmapped MIDI', regionId: '99999', state: 'running', followAction: 'again', launchStyle: 'oneshot' } } },
  };
  HX.mountSession();
  const aClip = HX.findClip('cue:130:0');
  const mClip = HX.findClip('cue:140:0');
  const uClip = HX.findClip('cue:150:0');
  const aLen = viewSession.querySelector('[data-key="stop:130"]').querySelector('.tstat-len').textContent;
  const mLen = viewSession.querySelector('[data-key="stop:140"]').querySelector('.tstat-len').textContent;
  const uLen = viewSession.querySelector('[data-key="stop:150"]').querySelector('.tstat-len').textContent;
  const uProg = viewSession.querySelector('[data-key="150:0"]').querySelector('.prog').style.width || '0';

  /* Rapid poll jitter on positionFraction must NOT inflate playCount from 1 to 9 within <60% of loop duration */
  HX.cues.tracks['140'].slots[0].positionFraction = 0.8;
  HX.emit('cues');
  HX.cues.tracks['140'].slots[0].positionFraction = 0.1;
  HX.emit('cues');
  HX.cues.tracks['140'].slots[0].positionFraction = 0.9;
  HX.emit('cues');
  HX.cues.tracks['140'].slots[0].positionFraction = 0.05;
  HX.emit('cues');
  const mCntAfterJitter = viewSession.querySelector('[data-key="stop:140"]').querySelector('.tstat-cnt').textContent;

  console.log(JSON.stringify({
    audio: aClip && { len: aClip.clip.len, lenKnown: aClip.clip.lenKnown, peaksLen: aClip.clip.peaks ? aClip.clip.peaks.length : 0, sourceRegionId: aClip.clip.sourceRegionId },
    midi: mClip && { len: mClip.clip.len, lenKnown: mClip.clip.lenKnown, notesLen: mClip.clip.notes.length, sourceRegionId: mClip.clip.sourceRegionId },
    unknown: uClip && { len: uClip.clip.len, lenKnown: uClip.clip.lenKnown },
    aLen, mLen, uLen, uProg, mCntAfterJitter,
  }));
})();
""")
        self.assertEqual(out["audio"], {"len": 32, "lenKnown": True, "peaksLen": 3, "sourceRegionId": "154"})
        self.assertEqual(out["midi"], {"len": 16, "lenKnown": True, "notesLen": 1, "sourceRegionId": "254"})
        self.assertFalse(out["unknown"]["lenKnown"])
        self.assertEqual(out["aLen"], "32")
        self.assertEqual(out["mLen"], "16")
        self.assertEqual(out["uLen"], "—", "Unknown length must display em-dash, never fabricated 4")
        self.assertEqual(out["uProg"], "0", "Unknown length must not synthesize a fake progress bar")
        self.assertEqual(out["mCntAfterJitter"], "1", "Rapid jitter within <60% loop duration must not increment count")

    def test_persistence_empty_no_stop_folded_group_count_and_engine_error_clear(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  /* Engine rejects cue_set_props on empty slots (simulates engine 0.5.0) */
  const origCall = HX.mcp.call.bind(HX.mcp);
  HX.mcp.call = async (name, args) => {
    if (name === 'cue_set_props' && args && args.track_id === 't1' && args.slot === 2) {
      throw new Error('empty slot has no cue props on 0.5.0');
    }
    return origCall(name, args);
  };
  let folded = false;
  const grpObj = { id: 'g1', name: 'Drums Bus', busId: 'g1', folded: false, members: [{ trackId: 't2' }, { trackId: 't3' }] };
  HX.groups = {
    ofBus: (t) => (t && t.id === 'g1' ? grpObj : null),
    ofMember: (t) => (t && (t.id === 't2' || t.id === 't3') ? grpObj : null),
    hidden: (t) => !!(folded && t && (t.id === 't2' || t.id === 't3')),
    toggleFold: (g) => { folded = !folded; g.folded = folded; HX.emit('session-light'); },
  };
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'PersistSong', path: '/tmp/PersistSong', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 't1', name: 'Lead', kind: 'audio', color: '#e05a54', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 'g1', name: 'Drums Bus', kind: 'bus', isGroup: true, color: '#de9b52', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 't2', name: 'Kick', kind: 'audio', color: '#de9b52', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 't3', name: 'Snare', kind: 'audio', color: '#8cbe68', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 4;
  HX.cues.rolling = true;
  HX.cues.at = Date.now();
  HX.cues.tracks = {
    t1: { playingSlot: 0, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Vox 1', regionId: 'r1', state: 'running', beats: 16, followAction: 'again', positionFraction: 0.4, lengthSeconds: 8 } } },
    t2: { playingSlot: 0, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Kick 1', regionId: 'r2', state: 'running', beats: 8, followAction: 'again', positionFraction: 0.5, lengthSeconds: 4 } } },
    t3: { playingSlot: 0, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Snare 1', regionId: 'r3', state: 'running', beats: 8, followAction: 'again', positionFraction: 0.5, lengthSeconds: 4 } } },
  };
  HX.mountSession();

  /* F11: Unfolded vs Folded group count must BOTH show "3 playing" */
  const allUnfolded = viewSession.querySelector('[data-key="stop:all"]').querySelector('.tstat-all-cnt').textContent;
  HX.groups.toggleFold(grpObj);
  const allFolded = viewSession.querySelector('[data-key="stop:all"]').querySelector('.tstat-all-cnt').textContent;
  HX.groups.toggleFold(grpObj);

  /* F8: Remove Stop Button on empty slot t1:2 must apply .no-stop even on 0.5.0 error and suppress cue_stop on click */
  await HX.setEmptyStopButton('t1', 2, true);
  const noStopClass = viewSession.querySelector('[data-key="t1:2"]').classList.contains('no-stop');
  mcpCalls.length = 0;
  viewSession.querySelector('[data-key="t1:2"]').click();
  const stopCallsOnNoStop = mcpCalls.filter((c) => c.name === 'cue_stop').length;

  /* F7 + F10: Rename scene with tempo/meter and deactivate t1:0, then simulate fresh reload */
  HX.renameScene(0, 'Drop 132 BPM 4/4');
  viewSession.querySelector('[data-key="t1:0"]').querySelector('.slot-name').click();
  await HX.toggleDeactivateSelectedSlots();
  const savedRaw = localStorage.getItem('hx.sessionGrid./tmp/PersistSong');

  /* F12: Engine disconnect/error must immediately clear playing lights & progress */
  HX.cues.error = 'connection refused';
  HX.emit('cues-error', 'connection refused');
  const playingAfterErr = viewSession.querySelectorAll('.slot.playing').length;
  const headerPlayAfterErr = viewSession.querySelectorAll('.col-h.playing').length;
  const stopAllAfterErr = viewSession.querySelector('[data-key="stop:all"]').querySelector('.tstat-all-cnt').textContent;
  const progAfterErr = viewSession.querySelector('[data-key="t1:0"]').querySelector('.prog').style.width || '0';

  /* Simulate reload into a fresh session mount using same localStorage */
  HX.cues.error = '';
  const origSession = HX.S.session;
  HX.S.session = Object.assign({}, origSession, { path: '/tmp/OtherSession' });
  HX.emit('session');
  HX.S.session = origSession;
  HX.emit('session');
  const reloadedSceneName = viewSession.querySelector('[data-key="scene:0"]').querySelector('.scene-name').textContent;
  const reloadedHasTempo = viewSession.querySelector('[data-key="scene:0"]').classList.contains('has-tempo');
  const reloadedDeact = viewSession.querySelector('[data-key="t1:0"]').classList.contains('deactivated');
  const reloadedNoStop = viewSession.querySelector('[data-key="t1:2"]').classList.contains('no-stop');

  console.log(JSON.stringify({
    allUnfolded, allFolded, noStopClass, stopCallsOnNoStop,
    hasSaved: !!savedRaw,
    playingAfterErr, headerPlayAfterErr, stopAllAfterErr, progAfterErr,
    reloadedSceneName, reloadedHasTempo, reloadedDeact, reloadedNoStop,
  }));
})();
""")
        self.assertEqual(out["allUnfolded"], "3 playing")
        self.assertEqual(out["allFolded"], "3 playing", "Folding a group must not drop playing track count")
        self.assertTrue(out["noStopClass"], "Remove Stop Button must set .no-stop even on engine 0.5.0")
        self.assertEqual(out["stopCallsOnNoStop"], 0, "Clicking an empty .no-stop slot must not stop the track")
        self.assertTrue(out["hasSaved"])
        self.assertEqual(out["playingAfterErr"], 0, "Engine error must clear playing slot lights immediately")
        self.assertEqual(out["headerPlayAfterErr"], 0, "Engine error must clear playing header lights immediately")
        self.assertEqual(out["stopAllAfterErr"], "", "Engine error must clear stop:all playing count")
        self.assertEqual(out["progAfterErr"], "0", "Engine error must clear slot progress bar")
        self.assertEqual(out["reloadedSceneName"], "Drop 132 BPM 4/4")
        self.assertTrue(out["reloadedHasTempo"])
        self.assertTrue(out["reloadedDeact"])
        self.assertTrue(out["reloadedNoStop"])


class TestRound2SerializedEditsUndoJumpAndCancel(unittest.TestCase):
    def test_drag_onto_playing_slot_serializes_stops_first_rejects_cross_type_and_undo_redo(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  let inflight = 0, maxInflight = 0;
  const seqLog = [];
  HX.mcp.call = async (name, args) => {
    inflight += 1;
    if (inflight > maxInflight) maxInflight = inflight;
    seqLog.push({ name, args: JSON.parse(JSON.stringify(args || {})) });
    await new Promise((r) => Promise.resolve().then(r));
    inflight -= 1;
    return { ok: true };
  };
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'DragUndo', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 'a1', name: 'Drums', kind: 'audio', color: '#e05a54', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 'a2', name: 'Bass', kind: 'audio', color: '#56b986', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 'm1', name: 'Synth', kind: 'midi', color: '#6488dc', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 4;
  HX.cues.rolling = true;
  HX.cues.tracks = {
    a1: { playingSlot: 0, dataType: 'audio', slots: {
      0: { slot: 0, empty: false, name: 'Beat 1', regionId: 'r_beat1', state: 'running', followAction: 'jump', jumpTargets: [2], launchStyle: 'oneshot', quantize: 'bar' },
    } },
    a2: { playingSlot: 0, dataType: 'audio', slots: {
      0: { slot: 0, empty: false, name: 'Bass 1', regionId: 'r_bass1', state: 'running', followAction: 'again', launchStyle: 'oneshot', quantize: 'bar' },
    } },
    m1: { playingSlot: -1, dataType: 'midi', slots: {} },
  };
  HX.mountSession();

  /* F14: Cross-track-type drag (audio -> midi) must be rejected in dragover AND moveOrCopySlot */
  const a1Slot = viewSession.querySelector('[data-key="a1:0"]');
  const m1Slot = viewSession.querySelector('[data-key="m1:0"]');
  const dt = { types: ['application/x-hx-cue-slot'], _d: {}, setData(k, v) { this._d[k] = v; }, getData(k) { return this._d[k] || ''; } };
  a1Slot.dispatch('dragstart', { dataTransfer: dt });
  const overMidi = m1Slot.dispatch('dragover', { dataTransfer: dt });
  a1Slot.dispatch('dragend', {});
  seqLog.length = 0;
  const crossOk = await HX.moveOrCopySlot('a1', 0, 'm1', 0, false);
  const crossCalls = seqLog.length;

  /* F1 + F9: Drag a1:0 onto occupied playing a2:0 -> stops a2 NOW before cue_set_clip, preserves jumpTargets, clears a1:0 */
  seqLog.length = 0;
  HX.S.history.length = 0;
  HX.S.future.length = 0;
  const moveOk = await HX.moveOrCopySlot('a1', 0, 'a2', 0, false);
  const stopIdx = seqLog.findIndex((c) => c.name === 'cue_stop' && c.args.track_id === 'a2' && c.args.now === true);
  const setDstIdx = seqLog.findIndex((c) => c.name === 'cue_set_clip' && c.args.track_id === 'a2' && c.args.slot === 0 && c.args.region_id === 'r_beat1');
  const jumpPropsCall = seqLog.find((c) => c.name === 'cue_set_props' && c.args.track_id === 'a2' && c.args.slot === 0 && c.args.follow_action === 'jump');
  const clearSrcIdx = seqLog.findIndex((c) => c.name === 'cue_set_clip' && c.args.track_id === 'a1' && c.args.slot === 0 && c.args.clear === true);
  const historyAfterMove = HX.S.history.length;
  const srcAfterMove = !!HX.cues.slot('a1', 0);
  const dstAfterMove = HX.cues.slot('a2', 0) && HX.cues.slot('a2', 0).name;

  /* Undo restores BOTH a1:0 ('Beat 1') and a2:0 ('Bass 1'); Redo moves 'Beat 1' back to a2:0 and clears a1:0 */
  await HX.undo();
  const afterUndo = {
    a1: HX.cues.slot('a1', 0) && HX.cues.slot('a1', 0).name,
    a2: HX.cues.slot('a2', 0) && HX.cues.slot('a2', 0).name,
  };
  await HX.redo();
  const afterRedo = {
    a1: HX.cues.slot('a1', 0) ? HX.cues.slot('a1', 0).name : null,
    a2: HX.cues.slot('a2', 0) && HX.cues.slot('a2', 0).name,
  };

  console.log(JSON.stringify({
    maxInflight,
    overMidiPrevented: overMidi.defaultPrevented,
    crossOk, crossCalls, moveOk,
    stopIdx, setDstIdx, clearSrcIdx,
    jumpTargets: jumpPropsCall && jumpPropsCall.args.jump_targets,
    historyAfterMove, srcAfterMove, dstAfterMove, afterUndo, afterRedo,
  }));
})();
""")
        self.assertEqual(out["maxInflight"], 1, "All cue MCP calls must execute strictly sequentially (no parallel burst)")
        self.assertFalse(out["overMidiPrevented"], "Audio clip dragover onto MIDI track must NOT allow drop")
        self.assertFalse(out["crossOk"], "moveOrCopySlot must reject audio->MIDI cross-type move")
        self.assertEqual(out["crossCalls"], 0)
        self.assertTrue(out["moveOk"])
        self.assertGreaterEqual(out["stopIdx"], 0, "Playing destination slot must be stopped with now:true first")
        self.assertGreater(out["setDstIdx"], out["stopIdx"], "cue_stop(now:true) must run BEFORE cue_set_clip on destination")
        self.assertGreater(out["clearSrcIdx"], out["setDstIdx"], "Source clear must run after destination write")
        self.assertEqual(out["jumpTargets"], [2], "Jump follow_action & targets must be preserved on move")
        self.assertEqual(out["historyAfterMove"], 1)
        self.assertFalse(out["srcAfterMove"], "Source must be cleared after move (zero duplicates)")
        self.assertEqual(out["dstAfterMove"], "Beat 1")
        self.assertEqual(out["afterUndo"], {"a1": "Beat 1", "a2": "Bass 1"})
        self.assertEqual(out["afterRedo"], {"a1": None, "a2": "Beat 1"})

    def test_jump_target_remapping_scene_undo_redo_and_honest_cancel_scene_launch(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  let engineRefusesCancel = true;
  const propsCalls = [];
  HX.mcp.call = async (name, args) => {
    if (name === 'cue_set_props') propsCalls.push(JSON.parse(JSON.stringify(args)));
    if (name === 'cue_list') {
      const sls = Object.values((HX.cues.tracks.t1 && HX.cues.tracks.t1.slots) || {})
        .filter((s) => s && !s.empty)
        .map((s) => (s.slot === 1
          ? Object.assign({}, s, { state: engineRefusesCancel ? 'waiting_to_start' : 'stopped', queued: engineRefusesCancel })
          : Object.assign({}, s)));
      return {
        tracks: [{
          trackId: 't1', playingSlot: 0,
          slots: sls,
        }],
      };
    }
    return { ok: true };
  };
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'SceneJumpCancel', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 't1', name: 'Drums', kind: 'audio', color: '#e05a54', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 4;
  HX.cues.tracks = {
    t1: { playingSlot: 0, dataType: 'audio', slots: {
      0: { slot: 0, empty: false, name: 'Intro', regionId: 'r0', state: 'running', followAction: 'jump', jumpTargets: [2] },
      1: { slot: 1, empty: false, name: 'Verse', regionId: 'r1', state: 'waiting_to_start', queued: true },
      2: { slot: 2, empty: false, name: 'Chorus', regionId: 'r2', state: 'stopped' },
    } },
  };
  HX.mountSession();

  /* F4: Engine 0.5.0 leaves slot 1 still queued after cancel attempt -> must return false & NEVER toast "Cancelled" */
  toasts.length = 0;
  const cancelFail = await HX.cancelSceneLaunch(1);
  const failToasts = toasts.slice();

  /* Now simulate an engine that actually unqueues slot 1 -> returns true & toasts "Cancelled" */
  engineRefusesCancel = false;
  toasts.length = 0;
  const cancelOk = await HX.cancelSceneLaunch(1);
  const okToasts = toasts.slice();

  /* F9: Insert Scene below row 0 -> row 2 shifts to row 3 AND unshifted row 0's jumpTargets remaps [2] -> [3] */
  propsCalls.length = 0;
  HX.S.history.length = 0;
  await HX.insertScene(0);
  const jtAfterInsert = HX.cues.slot('t1', 0).jumpTargets.slice();
  const propsAfterInsert = propsCalls.filter((c) => c.slot === 0 && c.follow_action === 'jump').map((c) => c.jump_targets);

  /* Undo Insert Scene restores row 0's jumpTargets back to [2] and moves 'Chorus' back to row 2; Redo puts it back to [3] */
  await HX.undo();
  const afterInsertUndo = { r2: HX.cues.slot('t1', 2) && HX.cues.slot('t1', 2).name, jt0: HX.cues.slot('t1', 0).jumpTargets.slice() };
  await HX.redo();
  const afterInsertRedo = { r3: HX.cues.slot('t1', 3) && HX.cues.slot('t1', 3).name, jt0: HX.cues.slot('t1', 0).jumpTargets.slice() };

  /* Reorder Scene 3 -> 1: row 0's jumpTargets remaps [3] -> [1], and Undo/Redo reverses it cleanly */
  await HX.reorderScene(3, 1);
  const jtAfterReorder = HX.cues.slot('t1', 0).jumpTargets.slice();
  await HX.undo();
  const jtAfterReorderUndo = HX.cues.slot('t1', 0).jumpTargets.slice();

  /* Rename Scene Undo/Redo */
  HX.renameScene(0, 'Verse 128 BPM');
  const nameAfterRename = viewSession.querySelector('[data-key="scene:0"]').querySelector('.scene-name').textContent;
  await HX.undo();
  const nameAfterRenameUndo = viewSession.querySelector('[data-key="scene:0"]').querySelector('.scene-name').textContent;
  await HX.redo();
  const nameAfterRenameRedo = viewSession.querySelector('[data-key="scene:0"]').querySelector('.scene-name').textContent;

  console.log(JSON.stringify({
    cancelFail, failToasts, cancelOk, okToasts,
    jtAfterInsert, propsAfterInsert,
    afterInsertUndo, afterInsertRedo,
    jtAfterReorder, jtAfterReorderUndo,
    nameAfterRename, nameAfterRenameUndo, nameAfterRenameRedo,
  }));
})();
""")
        self.assertFalse(out["cancelFail"], "cancelSceneLaunch must return false when fresh cue_list still shows queued")
        self.assertFalse(any("Cancelled" in t for t in out["failToasts"]), f"Must NEVER toast Cancelled when still queued: {out['failToasts']}")
        self.assertTrue(out["cancelOk"])
        self.assertTrue(any("Cancelled" in t for t in out["okToasts"]))
        self.assertEqual(out["jtAfterInsert"], [3], "Unshifted row 0 jumpTargets must remap [2] -> [3] on insertScene(0)")
        self.assertIn([3], out["propsAfterInsert"])
        self.assertEqual(out["afterInsertUndo"], {"r2": "Chorus", "jt0": [2]})
        self.assertEqual(out["afterInsertRedo"], {"r3": "Chorus", "jt0": [3]})
        self.assertEqual(out["jtAfterReorder"], [1], "Row 0 jumpTargets must remap [3] -> [1] on reorderScene(3, 1)")
        self.assertEqual(out["jtAfterReorderUndo"], [3])
        self.assertEqual(out["nameAfterRename"], "Verse 128 BPM")
        self.assertEqual(out["nameAfterRenameUndo"], "Scene 1")
        self.assertEqual(out["nameAfterRenameRedo"], "Verse 128 BPM")


class TestRound2DockingContrastA11yAndLayout(unittest.TestCase):
    def test_cue_props_survives_devices_rerender_tab_toggle_theme_and_zero_nested_buttons(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  /* Build a realistic #devices with .dev-head .seg buttons (Devices & Clip) + .dev-chain */
  const devHead = HX.h('div.dev-head', null,
    HX.h('div.seg', null,
      HX.h('button#tabDev', { type: 'button', onclick: () => { HX.S.ui.bottom = 'devices'; devChain.innerHTML = ''; } }, 'Devices'),
      HX.h('button#tabClip', { type: 'button', onclick: () => { HX.S.ui.bottom = 'clip'; devChain.innerHTML = ''; } }, 'Clip'),
    ),
  );
  devices.append(devHead);
  HX.S.ui.view = 'session';
  HX.S.ui.bottom = 'devices';
  HX.S.session = {
    name: 'A11yDock', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 't1', name: 'Drums', kind: 'audio', color: '#d2ba57', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 't2', name: 'Bass', kind: 'audio', color: '#8cbe68', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 4;
  HX.cues.rolling = true;
  HX.cues.at = Date.now();
  HX.cues.tracks = {
    t1: { playingSlot: 0, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Loop A', regionId: 'r1', state: 'running', beats: 16, lengthSeconds: 8, positionFraction: 0.25, followAction: 'again' } } },
    t2: { playingSlot: -1, dataType: 'audio', slots: {} },
  };
  HX.mountSession();

  /* Select clip t1:0 -> opens Clip view and mounts .cue-props inside sibling .cue-props-host */
  viewSession.querySelector('[data-key="t1:0"]').querySelector('.slot-name').click();
  await Promise.resolve();
  const host = devices.querySelector('.cue-props-host');

  /* F2a: Simulate devices.js wiping .dev-chain -> .cue-props MUST survive intact */
  devChain.innerHTML = '';
  HX.emit('devices');
  await Promise.resolve();
  const survivedChainWipe = !!(host && !host.hidden && host.querySelector('.cue-props') && devices.classList.contains('has-cue-props'));

  /* F2b: Click Devices tab (NO HX.emit('bottom')) -> hides host; Click Clip tab -> restores host */
  devHead.querySelector('#tabDev').click();
  await Promise.resolve();
  const hiddenOnDevicesTab = !!(host && host.hidden && !devices.classList.contains('has-cue-props'));
  devHead.querySelector('#tabClip').click();
  await Promise.resolve();
  const restoredOnClipTab = !!(host && !host.hidden && host.querySelector('.cue-props') && devices.classList.contains('has-cue-props'));

  /* F2c: Theme switch must keep .cue-props visible */
  HX.emit('theme', 'light');
  await Promise.resolve();
  const survivedTheme = !!(host && !host.hidden && host.querySelector('.cue-props'));

  /* F13 / R2-6: Valid ARIA grid -> row -> columnheader/gridcell & zero nested interactive controls */
  const allButtons = viewSession.querySelectorAll('.cell-k').filter((el) => el.getAttribute('role') === 'button');
  const nestedInteractive = allButtons.filter((el) => el.querySelectorAll('button').length > 0).length;
  const filledSlotRole = viewSession.querySelector('[data-key="t1:0"]').getAttribute('role');
  const emptySlotRole = viewSession.querySelector('[data-key="t2:0"]').getAttribute('role');
  const colHead = viewSession.querySelector('[data-tid="t2"]');
  const colHeadRole = colHead.getAttribute('role');
  const colHeadTabIndex = colHead.tabIndex;
  const colHeadSelBtn = colHead.querySelector('.col-h-sel');
  colHeadSelBtn.click();
  const selectedAfterHeaderKey = HX.S.ui.trackId;
  const tstatInfoHidden = viewSession.querySelector('[data-key="stop:t1"]').querySelector('.tstat-info').getAttribute('aria-hidden');
  const stopT1Desc = viewSession.querySelector('[data-key="stop:t1"]').getAttribute('aria-describedby');
  const stopT1Sr = viewSession.querySelector('[data-key="stop:t1"]').querySelector('.sr-only').textContent;
  const stopAllDesc = viewSession.querySelector('[data-key="stop:all"]').getAttribute('aria-describedby');
  const stopAllTxt = viewSession.querySelector('[data-key="stop:all"]').querySelector('.tstat-all-cnt').textContent;

  /* F6: Dynamic scene column width on narrow (390px) vs desktop viewport */
  viewSession.clientWidth = 390;
  HX.fitSession();
  const phoneCols = viewSession.querySelector('.sg-grid').style.gridTemplateColumns;
  const phoneScnVar = viewSession.style.getPropertyValue('--sg-scn-w');
  viewSession.clientWidth = 1200;
  HX.fitSession();
  const deskCols = viewSession.querySelector('.sg-grid').style.gridTemplateColumns;
  const deskScnVar = viewSession.style.getPropertyValue('--sg-scn-w');

  console.log(JSON.stringify({
    survivedChainWipe, hiddenOnDevicesTab, restoredOnClipTab, survivedTheme,
    nestedInteractive, filledSlotRole, emptySlotRole,
    colHeadRole, colHeadTabIndex, selectedAfterHeaderKey,
    tstatInfoHidden, stopT1Desc, stopT1Sr, stopAllDesc, stopAllTxt,
    phoneCols, phoneScnVar, deskCols, deskScnVar,
  }));
})();
""")
        self.assertTrue(out["survivedChainWipe"], ".cue-props must survive devices.js clearing .dev-chain")
        self.assertTrue(out["hiddenOnDevicesTab"], ".cue-props-host must hide when switching to Devices tab")
        self.assertTrue(out["restoredOnClipTab"], ".cue-props-host must reappear when switching back to Clip tab")
        self.assertTrue(out["survivedTheme"], ".cue-props-host must survive theme changes")
        self.assertEqual(out["nestedInteractive"], 0, "No role=button may contain a nested <button>")
        self.assertEqual(out["filledSlotRole"], "gridcell")
        self.assertEqual(out["emptySlotRole"], "gridcell")
        self.assertEqual(out["colHeadRole"], "columnheader")
        self.assertEqual(out["colHeadTabIndex"], -1)
        self.assertEqual(out["selectedAfterHeaderKey"], "t2")
        self.assertIsNone(out["tstatInfoHidden"], ".tstat-info must not be aria-hidden")
        self.assertEqual(out["stopT1Desc"], "tstat-sr-t1")
        self.assertIn("Playing loop", out["stopT1Sr"])
        self.assertIn("16 beats", out["stopT1Sr"])
        self.assertEqual(out["stopAllDesc"], "tstat-all-sr")
        self.assertEqual(out["stopAllTxt"], "1 playing")
        self.assertTrue(out["phoneCols"].endswith(" 160px"), f"Phone scene column should be 160px, got {out['phoneCols']}")
        self.assertEqual(out["phoneScnVar"], "160px")
        self.assertTrue(out["deskCols"].endswith(" 176px"), f"Desktop scene column should be 176px, got {out['deskCols']}")
        self.assertEqual(out["deskScnVar"], "176px")

    def test_css_zero_overlap_theme_contrast_tokens_and_centered_follow_stripes(self):
        css = CSS.read_text(encoding="utf-8")
        # F6: .view-session must NOT override .view's position: absolute; inset: 0 with position: relative
        m = re.search(r"(?m)^\.view-session\s*\{([^}]*)\}", css)
        self.assertIsNotNone(m)
        self.assertNotIn("position: relative", m.group(1), ".view-session must not set position: relative (breaks #main height containment)")
        # F5: Theme contrast tokens + dark badge backdrop behind playing/queued/recording triangles
        self.assertIn("--sg-play-text: #054d1e;", css)
        self.assertIn("--sg-play-text: #023313;", css)
        self.assertIn(".slot.clip.playing .slot-launch", css)
        self.assertIn("background: rgba(10, 14, 18, 0.88);", css)
        # F15: Follow-action stripe overlay centered on triangle
        self.assertRegex(css, r"\.slot\.clip\.has-follow\s+\.slot-launch::after\s*\{[^}]*left:\s*50%;[^}]*transform:\s*translate\(-50%,\s*-50%\)")
        # F2: Sibling .cue-props-host layout inside .devices.has-cue-props
        self.assertIn(".devices.has-cue-props > .cue-props-host", css)
        # F6: Phone toolbar hides .hx-width-val so .sg-bar never overflows horizontally at 390px
        self.assertIn(".view-session .sg-bar .hx-width-val", css)


class TestRound3LayoutBoundingAndNarrowStacking(unittest.TestCase):
    def test_mix_bounds_never_clips_bottom_tabs_and_narrow_devices_stacks_without_zero_height_chain(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'LayoutTest', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 't1', name: 'Drums', kind: 'audio', color: '#e05a54', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 8;
  HX.cues.tracks = { t1: { playingSlot: -1, dataType: 'audio', slots: {} } };
  HX.mountSession();
  const sgBar = viewSession.querySelector('.sg-bar');
  const mixRes = viewSession.querySelector('.sg-mix-resizer');
  const tabs = viewSession.querySelector('.sg-bottom-tabs');
  /* Simulate 1024x700 (#viewSession height = 234px, width = 743px) */
  viewSession.clientWidth = 743;
  viewSession.clientHeight = 234;
  sgBar.offsetHeight = 28;
  mixRes.offsetHeight = 4;
  tabs.offsetHeight = 24;
  const [min1024, max1024] = viewSession._mixBounds();
  const total1024 = 28 + 112 + 4 + max1024 + 24;
  /* Simulate 390x844 (#viewSession height = 217px, width = 390px) */
  viewSession.clientWidth = 390;
  viewSession.clientHeight = 217;
  sgBar.offsetHeight = 26;
  mixRes.offsetHeight = 4;
  tabs.offsetHeight = 23;
  const [min390, max390] = viewSession._mixBounds();
  const total390 = 26 + 108 + 4 + max390 + 23;
  console.log(JSON.stringify({ min1024, max1024, total1024, min390, max390, total390 }));
})();
""")
        self.assertLessEqual(out["total1024"], 234, f"1024x700 vertical budget {out['total1024']} exceeds 234px (would clip tabs/mixer)")
        self.assertGreaterEqual(out["max1024"], 46)
        self.assertLessEqual(out["total390"], 217, f"390x844 vertical budget {out['total390']} exceeds 217px (would clip tabs/mixer)")
        self.assertGreaterEqual(out["max390"], 42)
        css = CSS.read_text(encoding="utf-8")
        self.assertRegex(
            css,
            r"@media\s*\(max-width:\s*768px\)\s*\{[\s\S]*?\.devices\.has-cue-props\s*>\s*\.dev-chain\s*\{[^}]*min-height:\s*88px",
            "Narrow viewports (<=768px) must stack .dev-chain with non-zero min-height so Clip View is never crushed to 0px",
        )
        self.assertIn(".view-session.sg-compact-h .sg-scroll { min-height: 84px; }", css)
        self.assertIn(".view-session.sg-narrow-w .sg-bar .hx-width-lbl,", css)
        self.assertNotIn("grid-template-rows: auto minmax(0, 1fr) auto;", css, "Old broken 3-row auto grid must be removed")

    def test_real_browser_layout_bounding_boxes_five_viewports(self):
        import os
        qa_url = os.environ.get("HYPNOMIX_QA_URL", "").strip()
        if not qa_url:
            self.skipTest("Set HYPNOMIX_QA_URL to run real-browser Playwright bounding-box verification")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright not installed in unit-test venv")
        viewports = [
            ("1440x900", 1440, 900),
            ("1280x800", 1280, 800),
            ("1024x700", 1024, 700),
            ("768x1024", 768, 1024),
            ("390x844", 390, 844),
        ]
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
            page.goto(qa_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_function("() => window.HX && HX.cues && HX.cues.available() && HX.S && HX.S.session && HX.S.session.tracks.length > 0", timeout=60000)
            page.evaluate(r"""() => {
              document.querySelectorAll('[inert]').forEach((el) => el.removeAttribute('inert'));
              document.querySelectorAll('.tour-offer button, .modal button').forEach((b) => { if (/not now|dismiss|close|skip/i.test(b.textContent || '')) b.click(); });
              document.querySelectorAll('.modal, .setup-wizard, [role="dialog"], .tour-offer').forEach((m) => { m.hidden = true; });
              HX.setView ? HX.setView('session') : (HX.S.ui.view = 'session', HX.emit('view', 'session'));
            }""")
            page.wait_for_selector("#viewSession .sg-grid .slot.clip", timeout=15000)
            page.evaluate("() => { const n = document.querySelector('#viewSession .slot.clip:not(.group-slot) .slot-name'); if (n) n.click(); }")
            for label, vw, vh in viewports:
                page.set_viewport_size({"width": vw, "height": vh})
                page.wait_for_timeout(450)
                page.evaluate("() => HX.fitSession && HX.fitSession({ auto: true })")
                page.wait_for_timeout(350)
                m = page.evaluate(r"""() => {
                  const vs = document.querySelector('#viewSession').getBoundingClientRect();
                  const dv = document.querySelector('#devices').getBoundingClientRect();
                  const tabs = document.querySelector('#viewSession .sg-bottom-tabs').getBoundingClientRect();
                  const mix = document.querySelector('#viewSession .sg-mix').getBoundingClientRect();
                  const ms = document.querySelector('#viewSession .sg-mix .sg-togs')?.getBoundingClientRect();
                  const bar = document.querySelector('#viewSession .sg-bar');
                  const chain = document.querySelector('#devices > .dev-chain').getBoundingClientRect();
                  const host = document.querySelector('#devices > .cue-props-host').getBoundingClientRect();
                  return {
                    overlapPx: Math.max(0, Math.round(vs.bottom - dv.top)),
                    tabsClippedPx: Math.max(0, Math.round(tabs.bottom - vs.bottom)),
                    mixClippedPx: Math.max(0, Math.round(mix.bottom - vs.bottom)),
                    msClippedPx: ms ? Math.max(0, Math.round(ms.bottom - mix.bottom)) : 0,
                    sgBarOverflowX: bar.scrollWidth > bar.clientWidth + 1,
                    pageOverflowX: document.documentElement.scrollWidth > window.innerWidth + 1,
                    chainH: Math.round(chain.height),
                    hostH: Math.round(host.height),
                    chainHostOverlap: Math.max(0, Math.round(Math.min(chain.bottom, host.bottom) - Math.max(chain.top, host.top))) * Math.max(0, Math.round(Math.min(chain.right, host.right) - Math.max(chain.left, host.left))),
                  };
                }""")
                self.assertEqual(m["overlapPx"], 0, f"{label}: #viewSession overlaps #devices: {m}")
                self.assertEqual(m["tabsClippedPx"], 0, f"{label}: .sg-bottom-tabs clipped: {m}")
                self.assertEqual(m["mixClippedPx"], 0, f"{label}: .sg-mix clipped: {m}")
                self.assertEqual(m["msClippedPx"], 0, f"{label}: M/S buttons clipped: {m}")
                self.assertFalse(m["sgBarOverflowX"], f"{label}: .sg-bar overflows horizontally: {m}")
                self.assertFalse(m["pageOverflowX"], f"{label}: page overflows horizontally: {m}")
                self.assertGreaterEqual(m["chainH"], 72, f"{label}: .dev-chain crushed: {m}")
                self.assertGreaterEqual(m["hostH"], 64, f"{label}: .cue-props-host crushed: {m}")
                self.assertEqual(m["chainHostOverlap"], 0, f"{label}: .dev-chain and .cue-props-host overlap: {m}")
            browser.close()


class TestRound3MultiSelectDragAndGridParity(unittest.TestCase):
    def test_multi_select_clip_drag_moves_copies_rejects_invalid_targets_and_undoes_in_one_step(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  let inflight = 0, maxInflight = 0;
  const calls = [];
  HX.mcp.call = async (name, args) => {
    inflight += 1;
    if (inflight > maxInflight) maxInflight = inflight;
    calls.push({ name, args: JSON.parse(JSON.stringify(args || {})) });
    await Promise.resolve();
    inflight -= 1;
    return { ok: true };
  };
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'MultiDrag', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 'a1', name: 'Audio 1', kind: 'audio', color: '#e05a54', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 'a2', name: 'Audio 2', kind: 'audio', color: '#de9b52', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 'a3', name: 'Audio 3', kind: 'audio', color: '#8cbe68', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 'm1', name: 'Synth', kind: 'midi', color: '#6488dc', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 6;
  HX.cues.tracks = {
    a1: { playingSlot: -1, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Clip 1', regionId: 'r1', state: 'stopped' } } },
    a2: { playingSlot: -1, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Clip 2', regionId: 'r2', state: 'stopped' } } },
    a3: { playingSlot: -1, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Clip 3', regionId: 'r3', state: 'stopped' } } },
    m1: { playingSlot: -1, dataType: 'midi', slots: {} },
  };
  HX.mountSession();

  /* Select 3 audio clips across columns (a1:0, a2:0, a3:0) */
  viewSession.querySelector('[data-key="a1:0"]').querySelector('.slot-name').click();
  viewSession.querySelector('[data-key="a2:0"]').querySelector('.slot-name').click({ metaKey: true });
  viewSession.querySelector('[data-key="a3:0"]').querySelector('.slot-name').click({ metaKey: true });

  const makeDt = () => ({ types: ['application/x-hx-cue-slot'], _d: {}, setData(k, v) { this._d[k] = v; }, getData(k) { return this._d[k] || ''; } });

  /* 1. Invalid target (shifting right by +1 puts a3 onto MIDI m1) must be rejected in dragover AND drop */
  const dtBad = makeDt();
  viewSession.querySelector('[data-key="a1:0"]').dispatch('dragstart', { dataTransfer: dtBad });
  const badOver = viewSession.querySelector('[data-key="a2:0"]').dispatch('dragover', { dataTransfer: dtBad });
  calls.length = 0;
  viewSession.querySelector('[data-key="a2:0"]').dispatch('drop', { dataTransfer: dtBad });
  await new Promise((r) => Promise.resolve().then(() => Promise.resolve().then(r)));
  const callsAfterBadDrop = calls.length;

  /* 2. Valid drag down by +3 rows (a1:0 -> a1:3) moves ALL 3 clips in ONE undo step */
  const dtGood = makeDt();
  HX.S.history.length = 0;
  calls.length = 0;
  viewSession.querySelector('[data-key="a1:0"]').dispatch('dragstart', { dataTransfer: dtGood });
  const goodOver = viewSession.querySelector('[data-key="a1:3"]').dispatch('dragover', { dataTransfer: dtGood });
  const parsed = JSON.parse(dtGood.getData('application/x-hx-cue-slot'));
  const moveOk = await HX.moveOrCopySlotSelection(parsed.trackId, parsed.slot, parsed.items, 'a1', 3, false);
  const afterMove = {
    r0: [HX.cues.slot('a1', 0), HX.cues.slot('a2', 0), HX.cues.slot('a3', 0)].map((x) => (x ? x.name : null)),
    r3: [HX.cues.slot('a1', 3), HX.cues.slot('a2', 3), HX.cues.slot('a3', 3)].map((x) => (x ? x.name : null)),
    histLen: HX.S.history.length,
  };

  /* 3. Single Undo restores ALL 3 clips to row 0; Single Redo moves ALL 3 back to row 3 */
  await HX.undo();
  const afterUndo = {
    r0: [HX.cues.slot('a1', 0), HX.cues.slot('a2', 0), HX.cues.slot('a3', 0)].map((x) => (x ? x.name : null)),
    r3: [HX.cues.slot('a1', 3), HX.cues.slot('a2', 3), HX.cues.slot('a3', 3)].map((x) => (x ? x.name : null)),
  };
  await HX.redo();
  const afterRedo = {
    r0: [HX.cues.slot('a1', 0), HX.cues.slot('a2', 0), HX.cues.slot('a3', 0)].map((x) => (x ? x.name : null)),
    r3: [HX.cues.slot('a1', 3), HX.cues.slot('a2', 3), HX.cues.slot('a3', 3)].map((x) => (x ? x.name : null)),
  };

  /* 4. Alt-copy from row 3 -> row 1 keeps row 3 intact and copies all 3 to row 1 */
  const copyItems = [{ trackId: 'a1', slot: 3, kind: 'audio' }, { trackId: 'a2', slot: 3, kind: 'audio' }, { trackId: 'a3', slot: 3, kind: 'audio' }];
  const copyOk = await HX.moveOrCopySlotSelection('a1', 3, copyItems, 'a1', 1, true);
  const afterCopy = {
    r1: [HX.cues.slot('a1', 1), HX.cues.slot('a2', 1), HX.cues.slot('a3', 1)].map((x) => (x ? x.name : null)),
    r3: [HX.cues.slot('a1', 3), HX.cues.slot('a2', 3), HX.cues.slot('a3', 3)].map((x) => (x ? x.name : null)),
  };

  console.log(JSON.stringify({
    maxInflight,
    badOverPrevented: badOver.defaultPrevented,
    callsAfterBadDrop,
    goodOverPrevented: goodOver.defaultPrevented,
    moveOk, afterMove, afterUndo, afterRedo, copyOk, afterCopy,
  }));
})();
""")
        self.assertEqual(out["maxInflight"], 1)
        self.assertFalse(out["badOverPrevented"], "Multi-drag landing any clip on wrong track type must be rejected")
        self.assertEqual(out["callsAfterBadDrop"], 0)
        self.assertTrue(out["goodOverPrevented"])
        self.assertTrue(out["moveOk"])
        self.assertEqual(out["afterMove"], {"r0": [None, None, None], "r3": ["Clip 1", "Clip 2", "Clip 3"], "histLen": 1})
        self.assertEqual(out["afterUndo"], {"r0": ["Clip 1", "Clip 2", "Clip 3"], "r3": [None, None, None]})
        self.assertEqual(out["afterRedo"], {"r0": [None, None, None], "r3": ["Clip 1", "Clip 2", "Clip 3"]})
        self.assertTrue(out["copyOk"])
        self.assertEqual(out["afterCopy"], {"r1": ["Clip 1", "Clip 2", "Clip 3"], "r3": ["Clip 1", "Clip 2", "Clip 3"]})

    def test_duplicate_scene_preserves_deactivated_state_in_ui_and_engine_and_undoes(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  const setCalls = [];
  HX.mcp.call = async (name, args) => {
    if (name === 'cue_set_clip') setCalls.push(JSON.parse(JSON.stringify(args)));
    return { ok: true };
  };
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'DupDeact', path: '/tmp/DupDeact', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 't1', name: 'Drums', kind: 'audio', color: '#e05a54', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 4;
  HX.cues.tracks = {
    t1: { playingSlot: -1, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Loop 1', regionId: 'r1', state: 'stopped' } } },
  };
  HX.mountSession();
  viewSession.querySelector('[data-key="t1:0"]').querySelector('.slot-name').click();
  await HX.toggleDeactivateSelectedSlots();
  setCalls.length = 0;
  await HX.duplicateScene(0);
  const uiDeact0 = viewSession.querySelector('[data-key="t1:0"]').classList.contains('deactivated');
  const uiDeact1 = viewSession.querySelector('[data-key="t1:1"]').classList.contains('deactivated');
  const engineDupCall = setCalls.find((c) => c.track_id === 't1' && c.slot === 1);
  const saved = JSON.parse(localStorage.getItem('hx.sessionGrid./tmp/DupDeact') || '{}');
  await HX.undo();
  const uiDeact1AfterUndo = viewSession.querySelector('[data-key="t1:1"]').classList.contains('deactivated');
  await HX.redo();
  const uiDeact1AfterRedo = viewSession.querySelector('[data-key="t1:1"]').classList.contains('deactivated');
  console.log(JSON.stringify({
    uiDeact0, uiDeact1,
    engineCueIsolated: !!(engineDupCall && engineDupCall.cue_isolated),
    savedDeact: saved.deactivated || [],
    uiDeact1AfterUndo, uiDeact1AfterRedo,
  }));
})();
""")
        self.assertTrue(out["uiDeact0"])
        self.assertTrue(out["uiDeact1"], "Duplicated scene slot must also carry .deactivated class in UI")
        self.assertTrue(out["engineCueIsolated"], "Duplicated scene slot must also set cue_isolated: true on engine")
        self.assertIn("t1:1", out["savedDeact"])
        self.assertFalse(out["uiDeact1AfterUndo"])
        self.assertTrue(out["uiDeact1AfterRedo"])

    def test_all_css_themes_pass_wcag_aa_contrast_for_session_text_and_marks(self):
        css = CSS.read_text(encoding="utf-8")

        def hex_rgb(hx):
            hx = hx.lstrip("#")
            return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))

        def mix_srgb(c1, w1, c2):
            return tuple(round(c1[i] * w1 + c2[i] * (1.0 - w1)) for i in range(3))

        def rel_lum(rgb):
            lin = []
            for v in rgb:
                s = v / 255.0
                lin.append(s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4)
            return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

        def cr(c1, c2):
            l1, l2 = rel_lum(c1), rel_lum(c2)
            return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)

        # Parse default :root --sg-play / --sg-play-text and all theme overrides
        root_play = re.search(r":root\s*\{[^}]*--sg-play:\s*(#[0-9a-fA-F]{6})[^}]*--sg-play-text:\s*(#[0-9a-fA-F]{6})", css)
        self.assertIsNotNone(root_play)
        def_play, def_text = hex_rgb(root_play.group(1)), hex_rgb(root_play.group(2))

        overrides = {}
        for m in re.finditer(r"((?:\[data-theme=\"[^\"]+\"\](?:\s*,\s*)?)+)\s*\{([^}]+)\}", css):
            body = m.group(2)
            p_m = re.search(r"--sg-play:\s*(#[0-9a-fA-F]{6})", body)
            t_m = re.search(r"--sg-play-text:\s*(#[0-9a-fA-F]{6})", body)
            if p_m or t_m:
                for tm in re.finditer(r'\[data-theme="([^"]+)"\]', m.group(1)):
                    overrides[tm.group(1)] = (
                        hex_rgb(p_m.group(1)) if p_m else def_play,
                        hex_rgb(t_m.group(1)) if t_m else def_text,
                    )

        themes = {}
        for m in re.finditer(r"(:root,\s*\[data-theme=\"dark\"\]|\[data-theme=\"([^\"]+)\"\])\s*\{([^}]+)\}", css):
            bg1_m = re.search(r"--bg1:\s*(#[0-9a-fA-F]{6})", m.group(3))
            if not bg1_m:
                continue
            name = m.group(2) or "dark"
            themes[name] = hex_rgb(bg1_m.group(1))

        self.assertGreaterEqual(len(themes), 12, f"Expected all 12 themes in app.css, got {list(themes.keys())}")
        self.assertIn("session-classic", themes)
        for name, bg1 in themes.items():
            play_rgb, text_rgb = overrides.get(name, (def_play, def_text))
            bg_stop = mix_srgb(play_rgb, 0.12, bg1)
            bg_scene = mix_srgb(play_rgb, 0.15, bg1)
            text_ratio = cr(text_rgb, bg_stop)
            mark_ratio_hdr = cr(play_rgb, bg_stop)
            mark_ratio_scn = cr(play_rgb, bg_scene)
            self.assertGreaterEqual(text_ratio, 4.5, f"Theme {name}: --sg-play-text contrast {text_ratio:.2f}:1 < 4.5:1")
            self.assertGreaterEqual(mark_ratio_hdr, 3.0, f"Theme {name}: --sg-play header/dot contrast {mark_ratio_hdr:.2f}:1 < 3.0:1")
            self.assertGreaterEqual(mark_ratio_scn, 3.0, f"Theme {name}: --sg-play scene contrast {mark_ratio_scn:.2f}:1 < 3.0:1")

    def test_cancel_scene_launch_handles_waiting_to_stop_on_empty_slots_honestly(self):
        out = run_node(self, BASE_DOM + r"""
(async () => {
  let keepWaitingStop = true;
  const calls = [];
  HX.mcp.call = async (name, args) => {
    calls.push({ name, args: JSON.parse(JSON.stringify(args || {})) });
    if (name === 'cue_list') {
      return {
        tracks: [
          {
            trackId: 't1', playingSlot: 0,
            slots: [
              { slot: 0, empty: false, name: 'Loop A', state: keepWaitingStop ? 'waiting_to_stop' : 'running' },
            ],
          },
          {
            trackId: 't2', playingSlot: -1,
            slots: [
              { slot: 1, empty: false, name: 'Fill B', state: 'stopped', queued: false },
            ],
          },
        ],
      };
    }
    return { ok: true };
  };
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'CancelWaitStop', tempo: 120, sampleRate: 48000,
    tracks: [
      { id: 't1', name: 'Drums', kind: 'audio', color: '#e05a54', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 't2', name: 'Bass', kind: 'audio', color: '#8cbe68', real: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
    returns: [],
    master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, meter: {} },
  };
  HX.cues.rows = 4;
  HX.cues.tracks = {
    t1: { playingSlot: 0, dataType: 'audio', slots: { 0: { slot: 0, empty: false, name: 'Loop A', regionId: 'r1', state: 'waiting_to_stop' } } },
    t2: { playingSlot: -1, dataType: 'audio', slots: { 1: { slot: 1, empty: false, name: 'Fill B', regionId: 'r2', state: 'waiting_to_start', queued: true } } },
  };
  HX.mountSession();

  /* Case 1: t2 unqueues, but t1 (empty at slot 1) STILL remains waiting_to_stop -> MUST re-launch t1:0 AND return false with NO "Cancelled" toast */
  toasts.length = 0;
  calls.length = 0;
  const resStillWaitStop = await HX.cancelSceneLaunch(1);
  const relaunchedT1 = calls.some((c) => c.name === 'cue_launch' && c.args.track_id === 't1' && c.args.slot === 0);
  const stoppedT2 = calls.some((c) => c.name === 'cue_stop' && c.args.track_id === 't2' && c.args.now === true);
  const falsePositiveToasts = toasts.slice();

  /* Case 2: engine confirms t1 returned to running & t2 stopped -> MUST return true and toast Cancelled */
  keepWaitingStop = false;
  HX.cues.tracks.t1.slots[0].state = 'waiting_to_stop';
  HX.cues.tracks.t2.slots[1].state = 'waiting_to_start';
  HX.cues.tracks.t2.slots[1].queued = true;
  toasts.length = 0;
  const resCleared = await HX.cancelSceneLaunch(1);
  const okToasts = toasts.slice();
  const localT1StateAfterOk = HX.cues.tracks.t1.slots[0].state;

  console.log(JSON.stringify({
    resStillWaitStop, relaunchedT1, stoppedT2, falsePositiveToasts,
    resCleared, okToasts, localT1StateAfterOk,
  }));
})();
""")
        self.assertTrue(out["relaunchedT1"], "Must attempt cue_launch on t1:0 to clear waiting_to_stop")
        self.assertTrue(out["stoppedT2"], "Must stop queued stopped-track t2 with now:true")
        self.assertFalse(out["resStillWaitStop"], "Must return false when empty-slot track still shows waiting_to_stop in fresh cue_list")
        self.assertFalse(any("Cancelled" in t for t in out["falsePositiveToasts"]), f"Must NEVER toast Cancelled while waiting_to_stop persists: {out['falsePositiveToasts']}")
        self.assertTrue(out["resCleared"])
        self.assertTrue(any("Cancelled" in t for t in out["okToasts"]))
        self.assertEqual(out["localT1StateAfterOk"], "running")


    def test_aria_grid_row_hierarchy_and_non_nested_group_column_headers(self):
        """R2-6: role=grid -> role=row -> role=columnheader/gridcell with sibling group header buttons."""
        out = run_node(self, BASE_DOM + r"""
(async () => {
  const grp = { id: 'g1', busId: 'g1', name: 'Drums', folded: false, members: [{ trackId: 't1' }] };
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'AriaGrid', tempo: 120, sampleRate: 48000, returns: [],
    master: { id: 'm', name: 'Master', color: '#888', faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    tracks: [
      { id: 'g1', name: 'Drums', color: '#45b7d1', kind: 'audio', isGroup: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
      { id: 't1', name: 'Kick', color: '#f59e0b', kind: 'audio', clips: [{ id: 'r1', name: 'Kick 1', real: true, kind: 'audio', start: 0, len: 16 }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
  };
  HX.groups = {
    ofBus: (t) => (t && t.id === 'g1' ? grp : null),
    ofMember: (t) => (t && t.id === 't1' ? grp : null),
    hidden: () => false,
    toggleFold: (g) => { g.folded = !g.folded; },
  };
  const cueTracks = {
    t1: {
      trackId: 't1', playingSlot: -1,
      slots: { 0: { slot: 0, name: 'Kick 1', state: 'stopped', empty: false } },
    },
  };
  HX.cues = {
    available: () => true,
    rows: 4,
    columns: () => HX.S.session.tracks,
    tracks: cueTracks,
    slot: (tid, n) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[n]) || null,
    kick: () => {},
  };
  HX.mountSession();
  const grid = viewSession.querySelector('.sg-grid');
  const gridRole = grid.getAttribute('role');
  const rows = grid.querySelectorAll('.sg-row');
  const allRowsHaveRole = rows.length >= 3 && rows.every((r) => r.getAttribute('role') === 'row' && r.parentNode === grid);
  const gridcells = grid.querySelectorAll('.cell-k');
  const allGridcellsValid = gridcells.length > 0 && gridcells.every((c) => c.getAttribute('role') === 'gridcell' && c.parentNode && c.parentNode.getAttribute('role') === 'row');
  const colHeads = grid.querySelectorAll('.col-h');
  const allColHeadsValid = colHeads.length === 3 && colHeads.every((c) => c.getAttribute('role') === 'columnheader' && c.tabIndex < 0 && c.parentNode && c.parentNode.getAttribute('role') === 'row');
  const grpHead = grid.querySelector('[data-tid="g1"]');
  const foldBtn = grpHead.querySelector('.grp-fold');
  const selBtn = grpHead.querySelector('.col-h-sel');
  const siblingButtons = !!(foldBtn && selBtn && foldBtn.parentNode === grpHead && selBtn.parentNode === grpHead && foldBtn.tagName === 'BUTTON' && selBtn.tagName === 'BUTTON');
  const nestedInFold = foldBtn ? foldBtn.querySelectorAll('button').length : -1;
  const nestedInSel = selBtn ? selBtn.querySelectorAll('button').length : -1;
  const interactiveWithNestedBtn = colHeads.filter((c) => c.tabIndex >= 0 && c.querySelectorAll('button').length > 0).length;
  foldBtn.click();
  const foldedAfterClick = grp.folded;
  selBtn.click();
  const selectedAfterClick = HX.S.ui.trackId;
  console.log(JSON.stringify({
    gridRole, allRowsHaveRole, allGridcellsValid, allColHeadsValid,
    siblingButtons, nestedInFold, nestedInSel, interactiveWithNestedBtn,
    foldedAfterClick, selectedAfterClick,
  }));
})();
""")
        self.assertEqual(out["gridRole"], "grid")
        self.assertTrue(out["allRowsHaveRole"], "Header, scene, and stop rows must be role=row inside role=grid")
        self.assertTrue(out["allGridcellsValid"], "Every cell-k must have role=gridcell inside a role=row parent")
        self.assertTrue(out["allColHeadsValid"], "Every columnheader must be non-focusable inside a role=row parent")
        self.assertTrue(out["siblingButtons"], "Group columnheader must contain sibling <button.grp-fold> and <button.col-h-sel>")
        self.assertEqual(out["nestedInFold"], 0)
        self.assertEqual(out["nestedInSel"], 0)
        self.assertEqual(out["interactiveWithNestedBtn"], 0)
        self.assertTrue(out["foldedAfterClick"])
        self.assertEqual(out["selectedAfterClick"], "g1")


    def test_launch_scene_applies_header_on_all_paths_and_select_next_scene_on_launch(self):
        """R2-7: Unified HX.launchScene applies tempo/meter headers everywhere and supports Select Next Scene on Launch."""
        out = run_node(self, BASE_DOM + r"""
(async () => {
  const bpmCalls = [], meterCalls = [], launchCalls = [];
  const prefStore = {};
  HX.prefs = { get: (k, d) => (k in prefStore ? prefStore[k] : d), set: (k, v) => { prefStore[k] = v; } };
  HX.tempo = { setBpm: (b) => bpmCalls.push(b), setMeter: (m) => meterCalls.push(m) };
  HX.launchScene = (n) => { launchCalls.push(n); };
  let lastMenu = null;
  HX.openContextMenu = (_x, _y, items) => { lastMenu = items; };
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'LaunchUnified', tempo: 120, sampleRate: 48000, returns: [],
    master: { id: 'm', name: 'Master', color: '#888', faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    tracks: [
      { id: 't1', name: 'Drums', color: '#f59e0b', kind: 'audio', clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
  };
  const cueTracks = {
    t1: { trackId: 't1', playingSlot: -1, slots: { 0: { slot: 0, name: 'Loop A', state: 'stopped', empty: false } } },
  };
  HX.cues = {
    available: () => true,
    rows: 4,
    columns: () => HX.S.session.tracks,
    tracks: cueTracks,
    slot: (tid, n) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[n]) || null,
    kick: () => {},
  };
  HX.mountSession();
  HX.renameScene(0, 'Chorus 128 BPM 3/4');

  /* Direct API / keyboard 1-8 call to HX.launchScene(0) must apply tempo & meter once;
     Select Next Scene on Launch defaults ON per Spec §3.4 so launching Scene 0 advances selection to Scene 1. */
  const defaultNext = HX.getSelectNextSceneOnLaunch();
  HX.launchScene(0);
  const afterDefault = {
    bpmCalls: bpmCalls.slice(),
    meterCalls: meterCalls.slice(),
    launchCalls: launchCalls.slice(),
    selectedScene: HX.getSelectedScene(),
    s1HasSel: viewSession.querySelector('[data-key="scene:1"]').classList.contains('sel'),
    s1TabIndex: viewSession.querySelector('[data-key="scene:1"]').tabIndex,
  };

  /* Scene context menu exposes Select Next Scene on Launch toggle (initially checked: true) */
  const s0 = viewSession.querySelector('[data-key="scene:0"]');
  s0.dispatch('contextmenu', { clientX: 10, clientY: 10 });
  const toggleItem = (lastMenu || []).find((it) => it && it.label === 'Select Next Scene on Launch');
  const menuCheckedBefore = toggleItem ? toggleItem.checked : null;
  if (toggleItem) toggleItem.run();
  const enabledAfterToggle = HX.getSelectNextSceneOnLaunch();

  /* With Select Next Scene OFF, launching Scene 0 keeps selection on Scene 0 */
  HX.launchScene(0);
  const selWhenOff = HX.getSelectedScene();

  /* Toggle back ON: launching Scene 1 advances to Scene 2 and Scene 3 clamps at 3 */
  HX.setSelectNextSceneOnLaunch(true);
  HX.launchScene(1);
  const selAfter1 = HX.getSelectedScene();
  HX.launchScene(3);
  const selAfterLast = HX.getSelectedScene();
  /* Launching via mouse click on Scene 0 must apply header exactly once (no double-call) */
  bpmCalls.length = 0; meterCalls.length = 0;
  viewSession.querySelector('[data-key="scene:0"]').click();
  const clickBpmCount = bpmCalls.length;
  const clickMeterCount = meterCalls.length;

  console.log(JSON.stringify({
    defaultNext, afterDefault, menuCheckedBefore, enabledAfterToggle,
    selWhenOff, selAfter1, selAfterLast, clickBpmCount, clickMeterCount,
  }));
})();
""")
        self.assertTrue(out["defaultNext"])
        self.assertEqual(out["afterDefault"]["bpmCalls"], [128])
        self.assertEqual(out["afterDefault"]["meterCalls"], ["3/4"])
        self.assertEqual(out["afterDefault"]["launchCalls"], [0])
        self.assertEqual(out["afterDefault"]["selectedScene"], 1)
        self.assertTrue(out["afterDefault"]["s1HasSel"])
        self.assertEqual(out["afterDefault"]["s1TabIndex"], 0)
        self.assertTrue(out["menuCheckedBefore"])
        self.assertFalse(out["enabledAfterToggle"])
        self.assertEqual(out["selWhenOff"], 0)
        self.assertEqual(out["selAfter1"], 2)
        self.assertEqual(out["selAfterLast"], 3)
        self.assertEqual(out["clickBpmCount"], 1, "Scene click must apply BPM header once via unified HX.launchScene")
        self.assertEqual(out["clickMeterCount"], 1, "Scene click must apply meter header once via unified HX.launchScene")


    def test_save_grid_state_never_clobbers_unloaded_session_on_early_cues_structure(self):
        """R2-8: Early cues-structure for a new session hydrates before saving and never overwrites localStorage."""
        out = run_node(self, BASE_DOM + r"""
(async () => {
  /* Pre-seed Session B's persisted state in localStorage */
  localStorage.setItem('hx.sessionGrid./tmp/SessionB', JSON.stringify({
    sceneNames: { '0': 'Drop 132 BPM 4/4' },
    deactivated: ['t1:0'],
    noStop: ['t1:1'],
    cueSources: {},
  }));

  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'SessionA', path: '/tmp/SessionA', tempo: 120, sampleRate: 48000, returns: [],
    master: { id: 'm', name: 'Master', color: '#888', faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    tracks: [
      { id: 't1', name: 'Drums', color: '#f59e0b', kind: 'audio', clips: [{ id: 'regB', name: 'Beat B', real: true, kind: 'audio', start: 0, len: 16 }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
  };
  const cueTracks = {
    t1: { trackId: 't1', playingSlot: -1, slots: { 0: { slot: 0, name: 'Beat B', state: 'stopped', empty: false, regionId: 'trigB' } } },
  };
  HX.cues = {
    available: () => true,
    rows: 2,
    columns: () => HX.S.session.tracks,
    tracks: cueTracks,
    slot: (tid, n) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[n]) || null,
    kick: () => {},
  };
  HX.mountSession();
  HX.renameScene(0, 'SessionA Intro');

  /* Switch S.session.path to Session B WITHOUT firing 'session' yet, and fire 'cues-structure' */
  HX.S.session.name = 'SessionB';
  HX.S.session.path = '/tmp/SessionB';
  HX.emit('cues-structure');

  const storedB = JSON.parse(localStorage.getItem('hx.sessionGrid./tmp/SessionB'));
  const storedA = JSON.parse(localStorage.getItem('hx.sessionGrid./tmp/SessionA'));
  const s0Text = viewSession.querySelector('[data-key="scene:0"]').querySelector('.scene-name').textContent;
  const slot0Deact = viewSession.querySelector('[data-key="t1:0"]').classList.contains('deactivated');
  const slot1NoStop = viewSession.querySelector('[data-key="t1:1"]').classList.contains('no-stop');

  /* Also verify switching to an unloaded Session C and calling setEmptyStopButton does NOT clobber Session C before load */
  localStorage.setItem('hx.sessionGrid./tmp/SessionC', JSON.stringify({
    sceneNames: { '0': 'Protected C' },
    deactivated: [],
    noStop: [],
    cueSources: {},
  }));
  HX.S.session.name = 'SessionC';
  HX.S.session.path = '/tmp/SessionC';
  await HX.setEmptyStopButton('t1', 1, false, { noUndo: true });
  const storedC = JSON.parse(localStorage.getItem('hx.sessionGrid./tmp/SessionC'));

  console.log(JSON.stringify({ storedA, storedB, storedC, s0Text, slot0Deact, slot1NoStop }));
})();
""")
        self.assertEqual(out["storedA"]["sceneNames"].get("0"), "SessionA Intro")
        self.assertEqual(out["storedB"]["sceneNames"].get("0"), "Drop 132 BPM 4/4", "Session B scene names must not be clobbered by Session A")
        self.assertIn("t1:0", out["storedB"]["deactivated"])
        self.assertIn("t1:1", out["storedB"]["noStop"])
        self.assertEqual(out["storedB"]["cueSources"].get("t1:0", {}).get("sourceRegionId"), "regB")
        self.assertEqual(out["s0Text"], "Drop 132 BPM 4/4")
        self.assertTrue(out["slot0Deact"])
        self.assertTrue(out["slot1NoStop"])
        self.assertEqual(out["storedC"]["sceneNames"].get("0"), "Protected C", "saveGridState guard must refuse overwriting unloaded Session C")


    def test_scene_launched_event_emits_once_after_send_for_click_keys_and_api(self):
        """Round 3 addendum: HX.launchScene emits 'scene-launched' {scene, quantize, viaFollow} once per launch after send."""
        out = run_node(self, BASE_DOM + r"""
(async () => {
  const trace = [];
  const events = [];
  HX.launch = { getGlobalQuantize: () => '1/2' };
  HX.launchScene = (n) => { trace.push('send:' + n); return { ok: true, scene: n }; };
  HX.on('scene-launched', (payload) => {
    trace.push('emit:' + payload.scene);
    events.push(payload);
  });
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'SceneEvent', tempo: 120, sampleRate: 48000, returns: [],
    master: { id: 'm', name: 'Master', color: '#888', faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    tracks: [
      { id: 't1', name: 'Drums', color: '#f59e0b', kind: 'audio', clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
  };
  const cueTracks = {
    t1: { trackId: 't1', playingSlot: -1, slots: { 0: { slot: 0, name: 'Loop A', state: 'stopped', empty: false } } },
  };
  HX.cues = {
    available: () => true,
    rows: 4,
    columns: () => HX.S.session.tracks,
    tracks: cueTracks,
    slot: (tid, n) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[n]) || null,
    kick: () => {},
  };
  HX.mountSession();

  /* Re-mounting must never double-wrap HX.launchScene */
  HX.mountSession();

  /* 1. Mouse click on Scene 1 (index 0) */
  viewSession.querySelector('[data-key="scene:0"]').click();
  const afterClick = events.slice();

  /* 2. Keyboard 1-8 shortcut path (exact app.js:4508 dispatch, verifying grid lets digit pass through) */
  const onDocKey = (e) => {
    if (!e.defaultPrevented && /^[1-8]$/.test(e.key) && HX.S.ui.view === 'session') HX.launchScene(+e.key - 1);
  };
  document.addEventListener('keydown', onDocKey);
  const slot0 = viewSession.querySelector('[data-key="t1:0"]');
  slot0.dispatch('keydown', { key: '3' });
  const afterKey = events.slice();

  /* 3. Direct API calls (default and explicit quantize + viaFollow) */
  HX.launchScene(1);
  const afterApiDefault = events.slice();
  HX.launchScene(3, { quantize: '4bars', viaFollow: true });
  const afterApiFollow = events.slice();

  console.log(JSON.stringify({
    trace, afterClick, afterKey, afterApiDefault, afterApiFollow,
  }));
})();
""")
        self.assertEqual(out["trace"], [
            "send:0", "emit:0",
            "send:2", "emit:2",
            "send:1", "emit:1",
            "send:3", "emit:3",
        ], "Each launch must send first and emit 'scene-launched' exactly once immediately after")
        self.assertEqual(len(out["afterClick"]), 1)
        self.assertEqual(out["afterClick"][0], {"scene": 0, "quantize": "1/2", "viaFollow": False})
        self.assertEqual(len(out["afterKey"]), 2)
        self.assertEqual(out["afterKey"][1], {"scene": 2, "quantize": "1/2", "viaFollow": False})
        self.assertEqual(len(out["afterApiDefault"]), 3)
        self.assertEqual(out["afterApiDefault"][2], {"scene": 1, "quantize": "1/2", "viaFollow": False})
        self.assertEqual(len(out["afterApiFollow"]), 4)
        self.assertEqual(out["afterApiFollow"][3], {"scene": 3, "quantize": "4bars", "viaFollow": True})


class TestRound4MergedReviewFixes(unittest.TestCase):
    def test_m04_waiting_for_retrigger_treated_as_playing_and_queued_in_clips(self):
        """M-04 (clips.js): waiting_for_retrigger must light slot .playing, .queued, column header, Track Status, and progress."""
        out = run_node(self, BASE_DOM + r"""
(async () => {
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'Retrigger', tempo: 120, sampleRate: 48000, returns: [],
    master: { id: 'm', name: 'Master', color: '#888', faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    tracks: [
      { id: 't1', name: 'Guitar', color: '#f59e0b', kind: 'audio', clips: [{ id: 'r1', name: 'Guitar A', real: true, kind: 'audio', start: 0, len: 8 }], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
  };
  const cueTracks = {
    t1: {
      trackId: 't1', playingSlot: 0,
      slots: {
        0: { slot: 0, name: 'Guitar A', state: 'waiting_for_retrigger', launchStyle: 'retrigger', beats: 8, progress: 0.25, empty: false },
      },
    },
  };
  HX.cues = {
    available: () => true,
    rows: 2,
    rolling: true,
    columns: () => HX.S.session.tracks,
    tracks: cueTracks,
    slot: (tid, n) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[n]) || null,
    kick: () => {},
  };
  HX.mountSession();
  HX.emit('cues');
  const slot0 = viewSession.querySelector('[data-key="t1:0"]');
  const colH = viewSession.querySelector('[data-tid="t1"]');
  const stopT1 = viewSession.querySelector('[data-key="stop:t1"]');
  const stopAll = viewSession.querySelector('[data-key="stop:all"]');
  const scene0 = viewSession.querySelector('[data-key="scene:0"]');
  console.log(JSON.stringify({
    slotPlaying: slot0.classList.contains('playing'),
    slotQueued: slot0.classList.contains('queued'),
    progWidth: slot0.querySelector('.prog').style.width,
    colPlaying: colH.classList.contains('playing'),
    stopPlaying: stopT1.classList.contains('playing'),
    stopAllTxt: stopAll.querySelector('.tstat-all-cnt').textContent,
    scenePlaying: scene0.classList.contains('playing'),
  }));
})();
""")
        self.assertTrue(out["slotPlaying"], "waiting_for_retrigger must set .playing on slot")
        self.assertTrue(out["slotQueued"], "waiting_for_retrigger must also keep .queued on slot")
        self.assertEqual(out["progWidth"], "25.00%")
        self.assertTrue(out["colPlaying"], "Column header must light .playing during waiting_for_retrigger")
        self.assertTrue(out["stopPlaying"], "Track Status must light .playing during waiting_for_retrigger")
        self.assertEqual(out["stopAllTxt"], "1 playing")
        self.assertTrue(out["scenePlaying"], "Scene 0 must stay .playing during waiting_for_retrigger")


    def test_m05_cues_tick_preserves_recording_class_on_recording_empty_slot(self):
        """M-05: 150ms cues poll in clips.js must not wipe .recording off a recording empty slot."""
        out = run_node(self, BASE_DOM + r"""
(async () => {
  let recActive = true;
  HX.launch = { isSlotRecording: (tid, slot) => recActive && String(tid) === 't1' && Number(slot) === 1 };
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'RecEmpty', tempo: 120, sampleRate: 48000, returns: [],
    master: { id: 'm', name: 'Master', color: '#888', faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    tracks: [
      { id: 't1', name: 'Guitar', color: '#f59e0b', kind: 'audio', arm: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
  };
  const cueTracks = { t1: { trackId: 't1', playingSlot: -1, slots: {} } };
  HX.cues = {
    available: () => true,
    rows: 2,
    rolling: true,
    columns: () => HX.S.session.tracks,
    tracks: cueTracks,
    slot: (tid, n) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[n]) || null,
    kick: () => {},
  };
  HX.mountSession();
  const emptySlot = viewSession.querySelector('[data-key="t1:1"]');
  /* Simulate launch_ui.js adding .recording at t=0ms, followed by clips.js cues poll at t=150ms */
  emptySlot.classList.add('recording');
  HX.emit('cues');
  const duringRec = emptySlot.classList.contains('recording');
  /* Once recording stops, cues poll must clear .recording cleanly */
  recActive = false;
  HX.emit('cues');
  const afterStop = emptySlot.classList.contains('recording');
  console.log(JSON.stringify({ duringRec, afterStop }));
})();
""")
        self.assertTrue(out["duringRec"], "cues tick must preserve .recording on an actively recording empty slot")
        self.assertFalse(out["afterStop"], "cues tick must clear .recording once recording stops")


    def test_m13_slot_key_ignores_keys_during_key_map_and_midi_map_modes(self):
        """M-13 (clips.js): slotKey must ignore Enter, Space, 0, Arrows, Delete while Key Map or MIDI Map mode is active."""
        out = run_node(self, BASE_DOM + r"""
(async () => {
  let keyMapOn = false, midiMapOn = false;
  HX.keyMap = { isMode: () => keyMapOn };
  HX.midiMap = { isMapMode: () => midiMapOn };
  const launched = [];
  HX.launch = (tid, n) => launched.push(tid + ':' + n);
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'MapMode', tempo: 120, sampleRate: 48000, returns: [],
    master: { id: 'm', name: 'Master', color: '#888', faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    tracks: [
      { id: 't1', name: 'Drums', color: '#f59e0b', kind: 'audio', clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
  };
  const cueTracks = {
    t1: { trackId: 't1', playingSlot: -1, slots: { 0: { slot: 0, name: 'Loop A', state: 'stopped', empty: false } } },
  };
  HX.cues = {
    available: () => true,
    rows: 2,
    columns: () => HX.S.session.tracks,
    tracks: cueTracks,
    slot: (tid, n) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[n]) || null,
    kick: () => {},
  };
  HX.mountSession();
  const slot0 = viewSession.querySelector('[data-key="t1:0"]');
  slot0.focus();

  /* Key Map mode ON: Enter, 0, ArrowDown must not launch, deactivate, or preventDefault */
  keyMapOn = true;
  const kmEnter = slot0.dispatch('keydown', { key: 'Enter' });
  const kmZero = slot0.dispatch('keydown', { key: '0' });
  const kmDown = slot0.dispatch('keydown', { key: 'ArrowDown' });
  const afterKeyMap = {
    launched: launched.slice(),
    deact: slot0.classList.contains('deactivated'),
    enterPrevented: !!kmEnter.defaultPrevented,
    zeroPrevented: !!kmZero.defaultPrevented,
    downPrevented: !!kmDown.defaultPrevented,
  };

  /* MIDI Map mode ON: Enter must also be ignored */
  keyMapOn = false; midiMapOn = true;
  const mmEnter = slot0.dispatch('keydown', { key: 'Enter' });
  const afterMidiMap = {
    launched: launched.slice(),
    enterPrevented: !!mmEnter.defaultPrevented,
  };

  /* Both map modes OFF: Enter launches normally */
  midiMapOn = false;
  const normalEnter = slot0.dispatch('keydown', { key: 'Enter' });
  const afterNormal = {
    launched: launched.slice(),
    enterPrevented: !!normalEnter.defaultPrevented,
  };

  console.log(JSON.stringify({ afterKeyMap, afterMidiMap, afterNormal }));
})();
""")
        self.assertEqual(out["afterKeyMap"]["launched"], [], "Enter in Key Map mode must not launch clip")
        self.assertFalse(out["afterKeyMap"]["deact"], "0 in Key Map mode must not deactivate clip")
        self.assertFalse(out["afterKeyMap"]["enterPrevented"])
        self.assertFalse(out["afterKeyMap"]["zeroPrevented"])
        self.assertFalse(out["afterKeyMap"]["downPrevented"])
        self.assertEqual(out["afterMidiMap"]["launched"], [], "Enter in MIDI Map mode must not launch clip")
        self.assertFalse(out["afterMidiMap"]["enterPrevented"])
        self.assertEqual(out["afterNormal"]["launched"], ["t1:0"])
        self.assertTrue(out["afterNormal"]["enterPrevented"])


    def test_r2_4_playing_and_queued_triangles_set_high_contrast_current_color_for_follow_stripes(self):
        """R2-4 (PARTIAL -> FIXED): .slot.clip.playing/queued/recording .tri and .scene.playing .tri set explicit color so has-follow currentColor stripes stay >= 3:1 (not 1.01:1 dark-on-black)."""
        css = CSS.read_text(encoding="utf-8")
        m_play = re.search(r"\.slot\.clip\.playing\s+\.tri\s*\{([^}]*)\}", css)
        m_queue = re.search(r"\.slot\.clip\.queued\s+\.tri\s*\{([^}]*)\}", css)
        m_rec = re.search(r"\.slot\.clip\.recording\s+\.tri\s*\{([^}]*)\}", css)
        m_scn = re.search(r"\.scene\.playing\s+\.tri\s*\{([^}]*)\}", css)
        self.assertIsNotNone(m_play)
        self.assertIsNotNone(m_queue)
        self.assertIsNotNone(m_rec)
        self.assertIsNotNone(m_scn)
        self.assertRegex(m_play.group(1), r"(?:^|;)\s*color:\s*#38e56e\b", ".slot.clip.playing .tri must set color: #38e56e for currentColor stripes")
        self.assertRegex(m_queue.group(1), r"(?:^|;)\s*color:\s*#38e56e\b", ".slot.clip.queued .tri must set color: #38e56e for currentColor stripes")
        self.assertRegex(m_rec.group(1), r"(?:^|;)\s*color:\s*#ff5566\b", ".slot.clip.recording .tri must set color: #ff5566 for currentColor stripes")
        self.assertRegex(m_scn.group(1), r"(?:^|;)\s*color:\s*var\(--sg-play\)", ".scene.playing .tri must set color: var(--sg-play) for currentColor stripes")


    def test_r2_6_grid_keeps_single_tab_stop_when_child_buttons_injected_into_scene_cells(self):
        """R2-6 (PARTIAL -> FIXED): Dynamically injected buttons inside .scene / .slot gridcells must stay tabIndex=-1 so the grid keeps a single Tab stop."""
        out = run_node(self, BASE_DOM + r"""
(async () => {
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'RoveGuard', tempo: 120, sampleRate: 48000, returns: [],
    master: { id: 'm', name: 'Master', color: '#888', faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    tracks: [
      { id: 't1', name: 'Drums', color: '#f59e0b', kind: 'audio', arm: true, clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
  };
  const cueTracks = {
    t1: { trackId: 't1', playingSlot: -1, slots: { 0: { slot: 0, name: 'Loop A', state: 'stopped', empty: false } } },
  };
  HX.cues = {
    available: () => true,
    rows: 2,
    columns: () => HX.S.session.tracks,
    tracks: cueTracks,
    slot: (tid, n) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[n]) || null,
    kick: () => {},
  };
  HX.mountSession();
  const grid = viewSession.querySelector('.sg-grid');
  /* Simulate launch_ui.js injecting focusable .scene-fa-btn (tabIndex 0) into .scene and .cue-rec-btn into .slot.empty */
  const s0 = grid.querySelector('[data-key="scene:0"]');
  const faBtn = document.createElement('button');
  faBtn.classList.add('scene-fa-btn');
  faBtn.tabIndex = 0;
  s0.append(faBtn);
  const e1 = grid.querySelector('[data-key="t1:1"]');
  const recBtn = document.createElement('button');
  recBtn.classList.add('cue-rec-btn');
  recBtn.tabIndex = 0;
  e1.append(recBtn);

  HX.emit('cues');

  const cellTabStops = grid.querySelectorAll('.cell-k').filter((el) => el.tabIndex === 0).map((el) => el.dataset.key);
  const innerFocusableBtns = grid.querySelectorAll('.cell-k').reduce((acc, el) => acc + el.querySelectorAll('button').filter((b) => b.tabIndex >= 0).length, 0);
  console.log(JSON.stringify({
    cellTabStops,
    innerFocusableBtns,
    faTabIndex: faBtn.tabIndex,
    recTabIndex: recBtn.tabIndex,
  }));
})();
""")
        self.assertEqual(out["cellTabStops"], ["t1:0"], "Grid body must keep exactly one roving Tab stop")
        self.assertEqual(out["innerFocusableBtns"], 0, "No button inside a .cell-k gridcell may have tabIndex >= 0")
        self.assertEqual(out["faTabIndex"], -1)
        self.assertEqual(out["recTabIndex"], -1)


    def test_r2_7_select_next_scene_defaults_on_and_stays_synced_with_launch_selected_scene(self):
        """R2-7 / M-11 (PARTIAL -> FIXED): Select Next Scene on Launch defaults ON and stays synced with HX.launch.setSelectedScene."""
        out = run_node(self, BASE_DOM + r"""
(async () => {
  const prefStore = {};
  HX.prefs = { get: (k, d) => (k in prefStore ? prefStore[k] : d), set: (k, v) => { prefStore[k] = v; } };
  let launchSel = 0;
  HX.launch = {
    getGlobalQuantize: () => '1bar',
    getSelectedScene: () => launchSel,
    setSelectedScene: (idx) => {
      launchSel = Math.max(0, Math.min(3, Math.floor(Number(idx) || 0)));
      HX.S.ui.selectedScene = launchSel;
      HX.emit('selected-scene', launchSel);
      return launchSel;
    },
  };
  /* Simulate follow_actions.js listening to 'scene-launched' and calling setSelectedScene(scene) */
  HX.on('scene-launched', (ev) => { HX.launch.setSelectedScene(ev.scene); });
  HX.launchScene = () => {};
  HX.S.ui.view = 'session';
  HX.S.session = {
    name: 'SelSync', tempo: 120, sampleRate: 48000, returns: [],
    master: { id: 'm', name: 'Master', color: '#888', faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    tracks: [
      { id: 't1', name: 'Drums', color: '#f59e0b', kind: 'audio', clips: [], faderDb: 0, pan: 0, mute: false, solo: false, meter: {} },
    ],
  };
  const cueTracks = {
    t1: { trackId: 't1', playingSlot: -1, slots: { 0: { slot: 0, name: 'Loop A', state: 'stopped', empty: false } } },
  };
  HX.cues = {
    available: () => true,
    rows: 4,
    columns: () => HX.S.session.tracks,
    tracks: cueTracks,
    slot: (tid, n) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[n]) || null,
    kick: () => {},
  };
  HX.mountSession();

  const defaultOn = HX.getSelectNextSceneOnLaunch();
  /* Launching Scene 0 with default ON must advance BOTH clips.js and HX.launch to Scene 1 */
  HX.launchScene(0);
  const afterLaunch0 = {
    gridSel: HX.getSelectedScene(),
    launchSel: HX.launch.getSelectedScene(),
    uiSel: HX.S.ui.selectedScene,
    domSelKeys: viewSession.querySelectorAll('.scene').filter((s) => s.classList.contains('sel')).map((s) => s.dataset.key),
  };

  /* External Scene Down via session_record.js emits 'selected-scene' -> clips.js must follow */
  HX.launch.setSelectedScene(2);
  const afterExt2 = {
    gridSel: HX.getSelectedScene(),
    launchSel: HX.launch.getSelectedScene(),
    domSelKeys: viewSession.querySelectorAll('.scene').filter((s) => s.classList.contains('sel')).map((s) => s.dataset.key),
  };

  /* Turning Select Next Scene OFF keeps both synced on launched scene 0 */
  HX.setSelectNextSceneOnLaunch(false);
  HX.launchScene(0);
  const afterOff0 = {
    prefVal: HX.getSelectNextSceneOnLaunch(),
    gridSel: HX.getSelectedScene(),
    launchSel: HX.launch.getSelectedScene(),
    domSelKeys: viewSession.querySelectorAll('.scene').filter((s) => s.classList.contains('sel')).map((s) => s.dataset.key),
  };

  console.log(JSON.stringify({ defaultOn, afterLaunch0, afterExt2, afterOff0 }));
})();
""")
        self.assertTrue(out["defaultOn"], "Spec §3.4: Select Next Scene on Launch must default ON")
        self.assertEqual(out["afterLaunch0"]["gridSel"], 1)
        self.assertEqual(out["afterLaunch0"]["launchSel"], 1, "clips.js and session_record.js must agree on selected scene 1")
        self.assertEqual(out["afterLaunch0"]["uiSel"], 1)
        self.assertEqual(out["afterLaunch0"]["domSelKeys"], ["scene:1"])
        self.assertEqual(out["afterExt2"]["gridSel"], 2)
        self.assertEqual(out["afterExt2"]["domSelKeys"], ["scene:2"])
        self.assertFalse(out["afterOff0"]["prefVal"])
        self.assertEqual(out["afterOff0"]["gridSel"], 0)
        self.assertEqual(out["afterOff0"]["launchSel"], 0)
        self.assertEqual(out["afterOff0"]["domSelKeys"], ["scene:0"])


class TestR65ResponsiveStopAndQuantLayout(unittest.TestCase):
    """R6-5: #btnStop visible & >=44x44 at 320/390/768, full untruncated Global Launch Quantisation, no sideways scroll in Session & Arrange."""

    TOUR_CSS = CSS.parent / "tour.css"
    LAUNCH_JS = JS / "launch.js"
    LAUNCH_UI_JS = JS / "launch_ui.js"

    def _active_css_at_width(self, css_text: str, width: int) -> str:
        """Return base rules + @media blocks active at CSS viewport `width`."""
        out = []
        i = 0
        n = len(css_text)
        while i < n:
            m = re.search(r"@media\s*([^{]+)\{", css_text[i:])
            if not m:
                out.append(css_text[i:])
                break
            out.append(css_text[i : i + m.start()])
            cond = m.group(1)
            j = i + m.end()
            depth = 1
            while j < n and depth > 0:
                if css_text[j] == "{":
                    depth += 1
                elif css_text[j] == "}":
                    depth -= 1
                j += 1
            body = css_text[i + m.end() : j - 1]
            # Evaluate max-width / min-width media conditions (ignore prefers-reduced-motion / height-only)
            ok = True
            if "prefers-reduced-motion" in cond or "max-height" in cond or "min-height" in cond:
                ok = False
            for mw in re.finditer(r"max-width:\s*(\d+)px", cond):
                if width > int(mw.group(1)):
                    ok = False
            for mn in re.finditer(r"min-width:\s*(\d+)px", cond):
                if width < int(mn.group(1)):
                    ok = False
            if ok:
                out.append(body)
            i = j
        return "\n".join(out)

    def _assert_width_layout(self, width: int, height: int):
        app_css = self._active_css_at_width(CSS.read_text(encoding="utf-8"), width)
        tour_css = self._active_css_at_width(self.TOUR_CSS.read_text(encoding="utf-8"), width)
        combined = app_css + "\n" + tour_css

        # 1. #btnStop must NEVER be hidden at this width and must declare >= 44x44 tappable target
        self.assertNotRegex(
            combined,
            r"#btnStop[^{]*\{[^}]*display:\s*none",
            f"Width {width}px: #btnStop must stay visible (never display:none)",
        )
        stop_rules = re.findall(r"#btnStop\s*\{([^}]*)\}", combined)
        self.assertTrue(stop_rules, f"Width {width}px: #btnStop must have explicit sizing rules")
        stop_body = " ".join(stop_rules)
        mw = re.search(r"min-width:\s*(\d+)px", stop_body)
        mh = re.search(r"min-height:\s*(\d+)px", stop_body)
        self.assertIsNotNone(mw, f"Width {width}px: #btnStop must set min-width >= 44px")
        self.assertIsNotNone(mh, f"Width {width}px: #btnStop must set min-height >= 44px")
        self.assertGreaterEqual(int(mw.group(1)), 44, f"Width {width}px: #btnStop min-width must be >= 44px")
        self.assertGreaterEqual(int(mh.group(1)), 44, f"Width {width}px: #btnStop min-height must be >= 44px")

        # 2. Global Launch Quantisation picker must switch to compact menu button (not crushed <select>) at narrow widths
        self.assertRegex(
            combined,
            r"\.launch-q-btn\s*\{[^}]*display:\s*inline-flex",
            f"Width {width}px: compact .launch-q-btn menu button must be displayed",
        )
        self.assertRegex(
            combined,
            r"\.launch-q-btn\s*\{[^}]*white-space:\s*nowrap",
            f"Width {width}px: .launch-q-btn must never wrap/truncate its value",
        )
        self.assertRegex(
            combined,
            r"\.sg-qbar\s+\.launch-q-sel[^{]*\{[^}]*display:\s*none",
            f"Width {width}px: native .launch-q-sel must yield to compact .launch-q-btn rather than truncating",
        )

        # 3. No sideways page scroll rules: .topbar/.transport wrap and .main allows shrinking to 0
        self.assertIn("flex-wrap: wrap", tour_css, f"Width {width}px: .topbar/.transport must wrap without sideways scroll")
        if width <= 600:
            self.assertIn(".main { min-width: 0; }", app_css, f"Width {width}px: .main must have min-width: 0")

        # 4. Real-browser verification in BOTH Session and Arrange views when HYPNOMIX_QA_URL is set
        import os
        qa_url = os.environ.get("HYPNOMIX_QA_URL", "").strip()
        if qa_url:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", headless=True)
                page = browser.new_context(viewport={"width": width, "height": height}).new_page()
                page.goto(qa_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_function("() => window.HX && HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks.length > 0", timeout=60000)
                page.evaluate(r"""() => {
                  document.querySelectorAll('[inert]').forEach((el) => el.removeAttribute('inert'));
                  document.querySelectorAll('.tour-offer button, .modal button').forEach((b) => { if (/not now|dismiss|close|skip/i.test(b.textContent || '')) b.click(); });
                  document.querySelectorAll('.modal, .setup-wizard, [role="dialog"], .tour-offer').forEach((m) => { m.hidden = true; });
                }""")
                for view in ("session", "arrange"):
                    page.evaluate(f"() => {{ HX.setView ? HX.setView('{view}') : (HX.S.ui.view = '{view}', HX.emit('view', '{view}')); }}")
                    page.wait_for_timeout(350)
                    if view == "session":
                        page.evaluate("() => HX.fitSession && HX.fitSession({ auto: true })")
                        page.wait_for_timeout(250)
                    m = page.evaluate(r"""() => {
                      const stop = document.getElementById('btnStop');
                      const sr = stop.getBoundingClientRect();
                      const scs = getComputedStyle(stop);
                      const qBtn = document.getElementById('globalLaunchQuantBtn');
                      const qSel = document.getElementById('globalLaunchQuant');
                      const qBtnVis = !!(qBtn && getComputedStyle(qBtn).display !== 'none' && qBtn.getBoundingClientRect().width > 0);
                      const qSelVis = !!(qSel && getComputedStyle(qSel).display !== 'none' && qSel.getBoundingClientRect().width > 0);
                      return {
                        overflowPx: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
                        stopVisible: scs.display !== 'none' && scs.visibility !== 'hidden',
                        stopW: sr.width,
                        stopH: sr.height,
                        stopInViewport: sr.left >= 0 && sr.right <= window.innerWidth + 1 && sr.top >= 0,
                        qBtnVis,
                        qBtnText: qBtn ? qBtn.textContent.trim() : '',
                        qBtnClipped: qBtnVis ? (qBtn.scrollWidth > qBtn.clientWidth + 1) : false,
                        qSelVis,
                        qSelW: qSelVis ? qSel.getBoundingClientRect().width : 0,
                      };
                    }""")
                    self.assertEqual(m["overflowPx"], 0, f"{width}px {view}: page scrolled sideways: {m}")
                    self.assertTrue(m["stopVisible"], f"{width}px {view}: #btnStop hidden: {m}")
                    self.assertGreaterEqual(m["stopW"], 44.0, f"{width}px {view}: #btnStop width < 44px: {m}")
                    self.assertGreaterEqual(m["stopH"], 44.0, f"{width}px {view}: #btnStop height < 44px: {m}")
                    self.assertTrue(m["stopInViewport"], f"{width}px {view}: #btnStop outside viewport: {m}")
                    if view == "session":
                        self.assertTrue(m["qBtnVis"] or m["qSelW"] >= 68.0, f"{width}px session: quant picker truncated: {m}")
                        if m["qBtnVis"]:
                            self.assertIn("1 Bar", m["qBtnText"], f"{width}px session: compact button missing full value: {m}")
                            self.assertFalse(m["qBtnClipped"], f"{width}px session: compact quant button text clipped: {m}")
                browser.close()

    def test_r6_5_layout_width_320_stop_and_quant_session_and_arrange(self):
        self._assert_width_layout(320, 568)

    def test_r6_5_layout_width_390_stop_and_quant_session_and_arrange(self):
        self._assert_width_layout(390, 844)

    def test_r6_5_layout_width_768_stop_and_quant_session_and_arrange(self):
        self._assert_width_layout(768, 1024)

    def test_r6_5_compact_quant_menu_button_opens_selects_and_syncs(self):
        """R6-5: launch_ui.js exposes compact #globalLaunchQuantBtn menu that shows full values and stays synced with L.setGlobalQuantize."""
        launch_src = self.LAUNCH_JS.read_text(encoding="utf-8")
        launch_ui_src = self.LAUNCH_UI_JS.read_text(encoding="utf-8")
        body = BASE_DOM + "\n" + r"""
(async () => {
  vm.runInContext(fs.readFileSync(process.argv[4], 'utf8'), ctx);
  vm.runInContext(fs.readFileSync(process.argv[5], 'utf8'), ctx);
  HX.S.session = { name: 'QuantMenu', tempo: 120, tracks: [], returns: [], master: { id: 'm', name: 'Master' } };
  const bar = HX.launch.mountGlobalBar();
  viewSession.append(bar);
  const btn = bar.querySelector('#globalLaunchQuantBtn');
  const sel = bar.querySelector('#globalLaunchQuant');
  const initText = btn ? btn.textContent.trim() : null;
  const initAria = btn ? btn.getAttribute('aria-haspopup') : null;
  /* Click opens menu with full option labels; choosing '8bars' updates value, select, and button text */
  if (btn) btn.click();
  const pop = document.body.querySelector('.hx-quant-pop');
  const menuLabels = pop ? pop.querySelectorAll('button').map((b) => b.textContent.trim()) : [];
  const opt8 = pop ? pop.querySelectorAll('button').find((b) => b.dataset.quant === '8bars') : null;
  if (opt8) opt8.click();
  const afterPick = {
    quant: HX.launch.getGlobalQuantize(),
    selVal: sel ? sel.value : null,
    btnText: btn ? btn.textContent.trim() : null,
    popClosed: !document.body.querySelector('.hx-quant-pop'),
  };
  /* External API change syncs button label too */
  HX.launch.setGlobalQuantize('sixteenth');
  const afterApi = {
    btnText: btn ? btn.textContent.trim() : null,
    selVal: sel ? sel.value : null,
  };
  console.log(JSON.stringify({ initText, initAria, menuLabels, afterPick, afterApi }));
})();
"""
        proc = subprocess.run(
            ["node", "-e", body, str(JS / "store.js"), str(JS / "cues.js"), str(JS / "clips.js"), str(self.LAUNCH_JS), str(self.LAUNCH_UI_JS)],
            capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(out["initText"], "1 Bar ▾")
        self.assertEqual(out["initAria"], "menu")
        self.assertIn("8 Bars", out["menuLabels"])
        self.assertIn("1 Bar", out["menuLabels"])
        self.assertIn("1/16", out["menuLabels"])
        self.assertEqual(out["afterPick"], {"quant": "8bars", "selVal": "8bars", "btnText": "8 Bars ▾", "popClosed": True})
        self.assertEqual(out["afterApi"], {"btnText": "1/16 ▾", "selVal": "sixteenth"})


class TestR78TouchTargetsAndZeroClipping(unittest.TestCase):
    """R7-8: >=44x44 touch targets at <=600px & coarse pointers, >=24x24 (WCAG 2.5.8) elsewhere, zero clipping of Create / More at 320, 390, 768."""

    TOUR_CSS = CSS.parent / "tour.css"
    LAUNCH_UI_JS = JS / "launch_ui.js"

    def _active_css(self, css_text: str, width: int, coarse: bool = False) -> str:
        out = []
        i = 0
        n = len(css_text)
        while i < n:
            m = re.search(r"@media\s*([^{]+)\{", css_text[i:])
            if not m:
                out.append(css_text[i:])
                break
            out.append(css_text[i : i + m.start()])
            cond = m.group(1)
            j = i + m.end()
            depth = 1
            while j < n and depth > 0:
                if css_text[j] == "{":
                    depth += 1
                elif css_text[j] == "}":
                    depth -= 1
                j += 1
            body = css_text[i + m.end() : j - 1]
            # Evaluate comma-separated media query list (OR across branches, AND within branch)
            matched_any = False
            for branch in cond.split(","):
                b = branch.strip()
                if not b or "prefers-reduced-motion" in b or "max-height" in b or "min-height" in b:
                    continue
                ok = True
                if "pointer: coarse" in b and not coarse:
                    ok = False
                if "pointer: fine" in b and coarse:
                    ok = False
                for mw in re.finditer(r"max-width:\s*(\d+)px", b):
                    if width > int(mw.group(1)):
                        ok = False
                for mn in re.finditer(r"min-width:\s*(\d+)px", b):
                    if width < int(mn.group(1)):
                        ok = False
                if ok:
                    matched_any = True
                    break
            if matched_any:
                out.append(body)
            i = j
        return "\n".join(out)

    def _max_dim(self, css_text: str, selector_pat: str, prop: str) -> int:
        vals = []
        for m in re.finditer(selector_pat + r"[^{]*\{([^}]*)\}", css_text):
            for pm in re.finditer(r"(?:^|;|\s)" + prop + r":\s*(\d+)px", m.group(1)):
                vals.append(int(pm.group(1)))
        return max(vals) if vals else 0

    def _assert_r78_at_width(self, width: int, height: int, coarse: bool = False):
        app_css = self._active_css(CSS.read_text(encoding="utf-8"), width, coarse=coarse)
        tour_css = self._active_css(self.TOUR_CSS.read_text(encoding="utf-8"), width, coarse=coarse)
        combined = app_css + "\n" + tour_css
        min_px = 44 if (width <= 600 or coarse) else 24

        # 1. Touch target minimums for #globalLaunchQuantBtn, #btnSceneUp/#btnSceneDown, and Session toolbar buttons
        self.assertGreaterEqual(self._max_dim(combined, r"\.launch-q-btn", "min-width"), min_px, f"width={width} coarse={coarse}: .launch-q-btn min-width < {min_px}")
        self.assertGreaterEqual(self._max_dim(combined, r"\.launch-q-btn", "min-height"), min_px, f"width={width} coarse={coarse}: .launch-q-btn min-height < {min_px}")
        self.assertGreaterEqual(self._max_dim(combined, r"\.sg-scene-nav\s+button", "min-width"), min_px, f"width={width} coarse={coarse}: .sg-scene-nav button min-width < {min_px}")
        self.assertGreaterEqual(self._max_dim(combined, r"\.sg-scene-nav\s+button", "min-height"), min_px, f"width={width} coarse={coarse}: .sg-scene-nav button min-height < {min_px}")
        self.assertGreaterEqual(self._max_dim(combined, r"\.sg-bar-btn", "min-width"), min_px, f"width={width} coarse={coarse}: .sg-bar-btn min-width < {min_px}")
        self.assertGreaterEqual(self._max_dim(combined, r"\.sg-bar-btn", "min-height"), min_px, f"width={width} coarse={coarse}: .sg-bar-btn min-height < {min_px}")
        self.assertGreaterEqual(self._max_dim(combined, r"\.hx-more-btn", "min-width"), min_px, f"width={width} coarse={coarse}: .hx-more-btn min-width < {min_px}")
        self.assertGreaterEqual(self._max_dim(combined, r"\.hx-more-btn", "min-height"), min_px, f"width={width} coarse={coarse}: .hx-more-btn min-height < {min_px}")

        # 2. Preserve 4cdc13cf: --top-h stays 104px at 601-960px (auto only at <=600px)
        tour_raw = self.TOUR_CSS.read_text(encoding="utf-8")
        self.assertRegex(tour_raw, r"@media\s*\(max-width:\s*960px\)\s*\{\s*\.app\s*\{\s*--top-h:\s*104px;")

        # 3. Phone appbar compacts brand + links so "Create ▾" never clips to "Creat"
        if width <= 600:
            self.assertRegex(combined, r"\.appbar\s+\.appbar-brand\s*\{[^}]*max-width:\s*18px")
            self.assertRegex(combined, r"\.sg-bar\s+\.gd-topbtn\s*\{[^}]*max-width:")

        # 4. Desktop (1440px) must NOT be forced into compact mode by hostW < 188
        launch_ui = self.LAUNCH_UI_JS.read_text(encoding="utf-8")
        self.assertNotIn("hostW < 188", launch_ui, "Desktop 1440px (176px scene col) must not be forced into .is-compact")

        # 5. Live headless Chrome check when HYPNOMIX_QA_URL is set
        import os
        qa_url = os.environ.get("HYPNOMIX_QA_URL", "").strip()
        if qa_url:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", headless=True)
                ctx = browser.new_context(viewport={"width": width, "height": height}, has_touch=coarse)
                page = ctx.new_page()
                if coarse:
                    cdp = ctx.new_cdp_session(page)
                    cdp.send("Emulation.setEmulatedMedia", {"features": [{"name": "pointer", "value": "coarse"}]})
                page.goto(qa_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_function("() => window.HX && HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks.length > 0", timeout=60000)
                page.evaluate(r"""() => {
                  document.querySelectorAll('[inert]').forEach((el) => el.removeAttribute('inert'));
                  document.querySelectorAll('.tour-offer button, .modal button').forEach((b) => { if (/not now|dismiss|close|skip/i.test(b.textContent || '')) b.click(); });
                  document.querySelectorAll('.modal, .setup-wizard, [role="dialog"], .tour-offer').forEach((m) => { m.hidden = true; });
                  HX.setView ? HX.setView('session') : (HX.S.ui.view = 'session', HX.emit('view', 'session'));
                }""")
                page.wait_for_timeout(400)
                page.evaluate("() => HX.fitSession && HX.fitSession({ auto: true })")
                page.wait_for_timeout(300)
                m = page.evaluate(r"""() => {
                  const iw = window.innerWidth;
                  const rect = (el) => {
                    if (!el) return null;
                    const r = el.getBoundingClientRect();
                    return { w: Math.round(r.width * 10) / 10, h: Math.round(r.height * 10) / 10, left: Math.round(r.left * 10) / 10, right: Math.round(r.right * 10) / 10 };
                  };
                  const qBtn = document.getElementById('globalLaunchQuantBtn');
                  const up = document.getElementById('btnSceneUp');
                  const dn = document.getElementById('btnSceneDown');
                  const createBtn = document.getElementById('btnCreateMenu');
                  const sgBar = document.querySelector('#viewSession .sg-bar');
                  const moreBtn = sgBar ? sgBar.querySelector('.hx-more-btn') : null;
                  const visBarBtns = sgBar ? Array.from(sgBar.querySelectorAll('button')).filter((b) => {
                    const r = b.getBoundingClientRect();
                    return r.width > 0 && r.height > 0 && !b.closest('[hidden]');
                  }).map((b) => ({ txt: (b.textContent || '').trim().slice(0, 20), w: Math.round(b.getBoundingClientRect().width), h: Math.round(b.getBoundingClientRect().height), right: Math.round(b.getBoundingClientRect().right) })) : [];
                  return {
                    iw,
                    overflowPx: Math.max(0, document.documentElement.scrollWidth - iw),
                    qBtn: rect(qBtn),
                    up: rect(up),
                    dn: rect(dn),
                    createBtn: rect(createBtn),
                    sgBarRight: sgBar ? Math.round(sgBar.getBoundingClientRect().right) : null,
                    sgBarOverflow: sgBar ? (sgBar.scrollWidth > sgBar.clientWidth + 1) : false,
                    moreBtn: rect(moreBtn),
                    visBarBtns,
                  };
                }""")
                browser.close()
                self.assertEqual(m["overflowPx"], 0, f"{width}px: page scrolled sideways: {m}")
                self.assertGreaterEqual(m["qBtn"]["w"], min_px, f"{width}px: #globalLaunchQuantBtn w < {min_px}: {m}")
                self.assertGreaterEqual(m["qBtn"]["h"], min_px, f"{width}px: #globalLaunchQuantBtn h < {min_px}: {m}")
                self.assertGreaterEqual(m["up"]["w"], min_px, f"{width}px: #btnSceneUp w < {min_px}: {m}")
                self.assertGreaterEqual(m["up"]["h"], min_px, f"{width}px: #btnSceneUp h < {min_px}: {m}")
                self.assertGreaterEqual(m["dn"]["w"], min_px, f"{width}px: #btnSceneDown w < {min_px}: {m}")
                self.assertGreaterEqual(m["dn"]["h"], min_px, f"{width}px: #btnSceneDown h < {min_px}: {m}")
                self.assertLessEqual(m["dn"]["right"], width + 1, f"{width}px: #btnSceneDown clipped right: {m}")
                self.assertLessEqual(m["createBtn"]["right"], width + 1, f"{width}px: Create button clipped right: {m}")
                self.assertFalse(m["sgBarOverflow"], f"{width}px: .sg-bar overflows horizontally: {m}")
                if m["moreBtn"] and m["moreBtn"]["w"] > 0:
                    self.assertLessEqual(m["moreBtn"]["right"], width + 1, f"{width}px: More button clipped right: {m}")
                for b in m["visBarBtns"]:
                    self.assertGreaterEqual(b["w"], min_px, f"{width}px: toolbar button {b} width < {min_px}")
                    self.assertGreaterEqual(b["h"], min_px, f"{width}px: toolbar button {b} height < {min_px}")
                    self.assertLessEqual(b["right"], width + 1, f"{width}px: toolbar button {b} clipped right")

    def test_r7_8_width_320_touch_targets_and_zero_clipping(self):
        self._assert_r78_at_width(320, 568, coarse=False)

    def test_r7_8_width_390_touch_targets_and_zero_clipping(self):
        self._assert_r78_at_width(390, 844, coarse=False)

    def test_r7_8_width_768_fine_and_coarse_touch_targets(self):
        self._assert_r78_at_width(768, 1024, coarse=False)
        self._assert_r78_at_width(768, 1024, coarse=True)


class TestR86TopbarPhoneNoOverlapNoClip(unittest.TestCase):
    """R8-6: at <=600px (320/360/390) and 768 (fine & coarse), .topbar grid row grows to fit content with zero overlap over Session bar, zero clipped topbar buttons, valid .noeng offset, and secondary top-bar controls collapsed into More at 320px."""

    TOUR_CSS = CSS.parent / "tour.css"
    LAUNCH_UI_JS = JS / "launch_ui.js"

    def _assert_r86_static(self, width: int):
        app_css = CSS.read_text(encoding="utf-8")
        tour_css = self.TOUR_CSS.read_text(encoding="utf-8")
        launch_ui = self.LAUNCH_UI_JS.read_text(encoding="utf-8")

        # Keep 4cdc13cf intact at <=960px and valid .noeng offset at <=600px
        self.assertRegex(tour_css, r"@media\s*\(max-width:\s*960px\)[^{]*\{[^}]*--top-h:\s*104px")
        self.assertRegex(tour_css, r"@media\s*\(max-width:\s*600px\)[^{]*\{[\s\S]*?\.noeng\s*\{\s*top:\s*calc\(var\(--app-h\)\s*\+\s*\d+px\)")

        if width <= 600:
            # Topbar grid row at <=600px must size to max-content so CSS Grid cannot shrink it below its content height
            m600 = re.search(r"@media\s*\(max-width:\s*600px\)\s*\{([\s\S]*?)\n\}\n", app_css)
            self.assertIsNotNone(m600, "Missing @media (max-width: 600px) shell grid block in app.css")
            blk = m600.group(1)
            self.assertRegex(
                blk,
                r"\.app\s*\{[^}]*grid-template-rows:\s*var\(--app-h\)\s+max-content\s+minmax\(0,\s*1fr\)",
                f"width={width}: .app @media (max-width: 600px) must use max-content for topbar grid row",
            )
            self.assertRegex(
                blk,
                r"\.app\.as-bottom-dock\s*\{[^}]*grid-template-rows:\s*var\(--app-h\)\s+max-content\s+minmax\(0,\s*1fr\)",
                f"width={width}: .app.as-bottom-dock @media (max-width: 600px) must use max-content for topbar grid row",
            )
            self.assertRegex(
                blk,
                r"\.topbar\s*\{[^}]*min-height:\s*max-content",
                f"width={width}: .topbar at <=600px must set min-height: max-content to prevent shrinking over Session bar",
            )
            self.assertRegex(
                blk,
                r"\.topbar\s+\.topbar-row1\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)",
                f"width={width}: .topbar-row1 at <=600px must use 1-column grid so side slots never clip topbar More",
            )
            # Secondary transport controls collapse into existing #transportPop More menu on narrow phones (owned by app.js)
            app_js = (JS / "app.js").read_text(encoding="utf-8")
            self.assertIn("tr-demoted-row", app_js, "app.js must own #transportPop .tr-demoted-row on narrow phones")

    def _assert_r86_live(self, width: int, height: int, coarse: bool):
        import os
        qa_url = os.environ.get("HYPNOMIX_QA_URL", "").strip()
        if not qa_url:
            return
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                ctx = browser.new_context(viewport={"width": width, "height": height}, has_touch=coarse)
                page = ctx.new_page()
                if coarse:
                    cdp = ctx.new_cdp_session(page)
                    cdp.send("Emulation.setEmulatedMedia", {"features": [{"name": "pointer", "value": "coarse"}]})
                page.goto(qa_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_function("() => window.HX && HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks.length > 0", timeout=60000)
                page.evaluate(r"""() => {
                  document.querySelectorAll('[inert]').forEach((el) => el.removeAttribute('inert'));
                  document.querySelectorAll('.tour-offer button, .modal button').forEach((b) => { if (/not now|dismiss|close|skip/i.test(b.textContent || '')) b.click(); });
                  document.querySelectorAll('.modal, .setup-wizard, [role="dialog"], .tour-offer').forEach((m) => { m.hidden = true; });
                  HX.setView ? HX.setView('session') : (HX.S.ui.view = 'session', HX.emit('view', 'session'));
                }""")
                page.wait_for_timeout(400)
                page.evaluate("() => HX.fitSession && HX.fitSession({ auto: true })")
                page.wait_for_timeout(300)
                m = page.evaluate(r"""() => {
                  const vw = window.innerWidth, vh = window.innerHeight;
                  const topbar = document.querySelector('.topbar');
                  const sgBar = document.querySelector('#viewSession .sg-bar');
                  const appbar = document.querySelector('.appbar');
                  const noeng = document.querySelector('.noeng');
                  const tr = topbar ? topbar.getBoundingClientRect() : null;
                  const sr = sgBar ? sgBar.getBoundingClientRect() : null;
                  const ar = appbar ? appbar.getBoundingClientRect() : null;
                  const visClipped = (rootEl) => {
                    if (!rootEl) return [];
                    const rr = rootEl.getBoundingClientRect();
                    const out = [];
                    rootEl.querySelectorAll('a, button, select').forEach((el) => {
                      if (el.closest('[hidden]') || el.closest('.top-pop')) return;
                      const cs = getComputedStyle(el);
                      if (cs.display === 'none' || cs.visibility === 'hidden') return;
                      const r = el.getBoundingClientRect();
                      if (r.width <= 0 || r.height <= 0) return;
                      if (r.right > Math.min(rr.right, vw) + 1 || r.left < -1 || r.bottom > rr.bottom + 1) {
                        out.push({ id: el.id || '', txt: (el.textContent || '').trim().slice(0, 24), l: Math.round(r.left), r: Math.round(r.right), t: Math.round(r.top), b: Math.round(r.bottom) });
                      }
                    });
                    return out;
                  };
                  const demotedCount = document.querySelectorAll('#transportPop .tr-demoted-row > *').length;
                  const clippedViewTabs = Array.from(document.querySelectorAll('#viewTabs button')).filter((b) => {
                    if (b.hidden) return false;
                    const cs = getComputedStyle(b);
                    if (cs.display === 'none') return false;
                    return b.scrollWidth > b.clientWidth + 1;
                  }).map((b) => (b.textContent || '').trim());
                  const noengTopPx = noeng ? parseFloat(getComputedStyle(noeng).top) : NaN;
                  const mainEl = document.querySelector('.main');
                  const botEl = document.querySelector('.bottom-row');
                  const mr = mainEl ? mainEl.getBoundingClientRect() : null;
                  const br = (botEl && getComputedStyle(botEl).display !== 'none') ? botEl.getBoundingClientRect() : null;
                  return {
                    vw, vh,
                    overflowPx: Math.max(0, Math.ceil(document.documentElement.scrollWidth - vw)),
                    topbarH: tr ? Math.round(tr.height) : 0,
                    topbarBottom: tr ? Math.round(tr.bottom) : 0,
                    topbarOverflowY: topbar ? Math.max(0, Math.ceil(topbar.scrollHeight - topbar.clientHeight - 1)) : 0,
                    sgBarTop: sr ? Math.round(sr.top) : 0,
                    topbarOverlapsSgBar: !!(tr && sr && tr.bottom > sr.top + 1),
                    mainOverlapsBottom: !!(mr && br && br.height > 0 && mr.bottom > br.top + 1),
                    mainH: mr ? Math.round(mr.height) : 0,
                    clippedTopbar: visClipped(topbar),
                    clippedAppbar: visClipped(appbar),
                    clippedSgBar: visClipped(sgBar),
                    clippedViewTabs,
                    demotedCount,
                    appbarH: ar ? Math.round(ar.height) : 0,
                    noengTopPx: Number.isFinite(noengTopPx) ? Math.round(noengTopPx) : null,
                  };
                }""")
                ctx.close()
            finally:
                browser.close()

        tag = f"{width}x{height} ({'coarse' if coarse else 'fine'})"
        self.assertEqual(m["overflowPx"], 0, f"{tag}: horizontal page scroll: {m}")
        self.assertEqual(m["topbarOverflowY"], 0, f"{tag}: .topbar overflows vertically: {m}")
        self.assertFalse(m["topbarOverlapsSgBar"], f"{tag}: .topbar overlaps Session bar: {m}")
        self.assertFalse(m["mainOverlapsBottom"], f"{tag}: .main overlaps .bottom-row: {m}")
        self.assertEqual(m["clippedTopbar"], [], f"{tag}: clipped topbar controls: {m}")
        self.assertEqual(m["clippedViewTabs"], [], f"{tag}: clipped #viewTabs buttons: {m}")
        self.assertEqual(m["clippedAppbar"], [], f"{tag}: clipped appbar controls: {m}")
        self.assertEqual(m["clippedSgBar"], [], f"{tag}: clipped Session bar controls: {m}")
        self.assertIsNotNone(m["noengTopPx"], f"{tag}: .noeng top must resolve to valid px: {m}")
        if width <= 600:
            self.assertGreaterEqual(m["noengTopPx"], m["appbarH"] + m["topbarH"] - 2, f"{tag}: .noeng overlaps .topbar: {m}")
        if width <= 360:
            self.assertGreater(m["demotedCount"], 0, f"{tag}: secondary transport items must collapse into More menu: {m}")
            self.assertLessEqual(m["topbarH"], 160, f"{tag}: .topbar too tall at narrow phone width: {m}")

    def test_r8_6_width_320_fine_and_coarse(self):
        self._assert_r86_static(320)
        self._assert_r86_live(320, 568, coarse=False)
        self._assert_r86_live(320, 568, coarse=True)

    def test_r8_6_width_360_fine_and_coarse(self):
        self._assert_r86_static(360)
        self._assert_r86_live(360, 640, coarse=False)
        self._assert_r86_live(360, 640, coarse=True)

    def test_r8_6_width_390_fine_and_coarse(self):
        self._assert_r86_static(390)
        self._assert_r86_live(390, 844, coarse=False)
        self._assert_r86_live(390, 844, coarse=True)

    def test_r8_6_width_768_fine_and_coarse(self):
        self._assert_r86_static(768)
        self._assert_r86_live(768, 1024, coarse=False)
        self._assert_r86_live(768, 1024, coarse=True)


class TestR93PhoneTransportZeroThrash(unittest.TestCase):
    """R9-3: single-owner idempotent syncTransportOverflow at <=480px (0 mutations over 3s idle with playback+meters rolling, focus on #btnSessionRec survives 3s)."""

    APP_JS = JS / "app.js"
    LAUNCH_UI_JS = JS / "launch_ui.js"

    def test_r9_3_single_owner_idempotent_no_meter_tick_observer(self):
        app_js = self.APP_JS.read_text(encoding="utf-8")
        launch_ui = self.LAUNCH_UI_JS.read_text(encoding="utf-8")

        # 1. launch_ui.js must no longer fight app.js with phoneTrObs / syncPhoneTransport
        self.assertNotIn("phoneTrObs", launch_ui, "R9-3: remove phoneTrObs from launch_ui.js")
        self.assertNotIn("syncPhoneTransport", launch_ui, "R9-3: remove syncPhoneTransport from launch_ui.js")

        # 2. app.js syncTransportOverflow owns <=480 phone mode directly and listens to orientationchange
        start = app_js.index("const syncTransportOverflow =")
        end = app_js.index("/* ── transport bar ── */", start)
        block = app_js[start:end]
        self.assertRegex(block, r"<=\s*480", "R9-3: syncTransportOverflow must handle <=480px phone mode directly")
        self.assertIn("orientationchange", block, "R9-3: syncTransportOverflow must hook orientationchange")
        # Must NOT observe characterData or subtree on #loudField (meter ticks)
        self.assertNotIn("characterData: true", block, "R9-3: #loudField observer must not fire on meter characterData ticks")
        self.assertNotIn("subtree: true", block, "R9-3: #loudField observer must not fire on meter subtree ticks")

    def test_r9_3_live_zero_mutations_and_focus_survives_3s_rolling(self):
        import os
        qa_url = os.environ.get("HYPNOMIX_QA_URL", "").strip()
        if not qa_url:
            self.skipTest("Set HYPNOMIX_QA_URL for live Chrome R9-3 verification")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
                page = ctx.new_page()
                page.goto(qa_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_function("() => window.HX && HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks.length > 0", timeout=60000)
                page.evaluate(r"""() => {
                  document.querySelectorAll('[inert]').forEach((el) => el.removeAttribute('inert'));
                  document.querySelectorAll('.tour-offer button, .modal button').forEach((b) => { if (/not now|dismiss|close|skip/i.test(b.textContent || '')) b.click(); });
                  document.querySelectorAll('.modal, .setup-wizard, [role="dialog"], .tour-offer').forEach((m) => { m.hidden = true; });
                  HX.setView ? HX.setView('session') : (HX.S.ui.view = 'session', HX.emit('view', 'session'));
                }""")
                page.wait_for_timeout(400)
                # Start playback so meters and transport are actively rolling
                page.evaluate("() => { const b = document.getElementById('btnPlay'); if (b) b.click(); }")
                page.wait_for_timeout(600)
                # Open More ▾ menu and focus #btnSessionRec inside #transportPop
                m = page.evaluate(r"""() => new Promise((resolve) => {
                  const moreBtn = document.getElementById('btnTransportMore');
                  const tr = document.getElementById('transport');
                  const pop = document.getElementById('transportPop');
                  const extras = document.getElementById('transportExtras');
                  if (moreBtn && pop && pop.hidden) moreBtn.click();
                  const recBtn = document.getElementById('btnSessionRec');
                  if (recBtn) recBtn.focus();
                  const focusedStart = document.activeElement && document.activeElement.id;
                  const demotedStart = document.querySelectorAll('#transportPop .tr-demoted-row > *').length;
                  let trMuts = 0, popMuts = 0;
                  const obsTr = new MutationObserver((list) => { trMuts += list.length; });
                  const obsPop = new MutationObserver((list) => { popMuts += list.length; });
                  obsTr.observe(tr, { childList: true });
                  if (extras) obsTr.observe(extras, { childList: true });
                  obsPop.observe(pop, { childList: true });
                  pop.querySelectorAll('.top-pop-row').forEach((r) => obsPop.observe(r, { childList: true }));
                  setTimeout(() => {
                    obsTr.disconnect();
                    obsPop.disconnect();
                    resolve({
                      rolling: !!((HX.S && HX.S.playing) || (HX.cues && HX.cues.rolling) || (document.getElementById('btnPlay') && document.getElementById('btnPlay').classList.contains('on'))),
                      focusedStart,
                      focusedEnd: document.activeElement && document.activeElement.id,
                      activeTagEnd: document.activeElement && document.activeElement.tagName,
                      popOpenEnd: !!(pop && !pop.hidden),
                      demotedStart,
                      demotedEnd: document.querySelectorAll('#transportPop .tr-demoted-row > *').length,
                      trMuts,
                      popMuts,
                    });
                  }, 3000);
                })""")
                # Stop playback cleanly
                page.evaluate("() => { const b = document.getElementById('btnStop'); if (b) b.click(); }")
                ctx.close()
            finally:
                browser.close()

        self.assertTrue(m["rolling"], f"Expected playback rolling during 3s idle window: {m}")
        self.assertEqual(m["focusedStart"], "btnSessionRec", f"Could not focus #btnSessionRec initially: {m}")
        self.assertGreater(m["demotedStart"], 0, f"Expected secondary controls demoted into #transportPop at 390px: {m}")
        self.assertEqual(m["trMuts"], 0, f"R9-3: #transport mutated during 3s idle: {m}")
        self.assertEqual(m["popMuts"], 0, f"R9-3: #transportPop mutated during 3s idle: {m}")
        self.assertEqual(m["focusedEnd"], "btnSessionRec", f"R9-3: focus on #btnSessionRec did not survive 3s: {m}")
        self.assertTrue(m["popOpenEnd"], f"R9-3: #transportPop unexpectedly closed: {m}")


class TestR96MoreMenuRotationViewportClamp(unittest.TestCase):
    """R9-6: open More menu (#transportPop) stays fully on screen (or closes) across 768x1024 -> 390x844 -> 768x1024 rotations."""

    APP_JS = JS / "app.js"

    def test_r9_6_top_menus_handle_resize_and_orientationchange(self):
        app_js = self.APP_JS.read_text(encoding="utf-8")
        start = app_js.index("const topMenus = [")
        end = app_js.index("/* ── Ableton-inspired top app bar menus", start)
        block = app_js[start:end]
        self.assertIn("resize", block, "R9-6: topMenus positioning must listen to window resize")
        self.assertIn("orientationchange", block, "R9-6: topMenus positioning must listen to window orientationchange")
        self.assertIn("positionTopMenu", block, "R9-6: extract positionTopMenu to clamp open popovers on resize/rotation")

    def test_r9_6_live_open_more_menu_rotate_768_390_768(self):
        import os
        qa_url = os.environ.get("HYPNOMIX_QA_URL", "").strip()
        if not qa_url:
            self.skipTest("Set HYPNOMIX_QA_URL for live Chrome R9-6 verification")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                ctx = browser.new_context(viewport={"width": 768, "height": 1024}, has_touch=True)
                page = ctx.new_page()
                page.goto(qa_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_function("() => window.HX && HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks.length > 0", timeout=60000)
                page.evaluate(r"""() => {
                  document.querySelectorAll('[inert]').forEach((el) => el.removeAttribute('inert'));
                  document.querySelectorAll('.tour-offer button, .modal button').forEach((b) => { if (/not now|dismiss|close|skip/i.test(b.textContent || '')) b.click(); });
                  document.querySelectorAll('.modal, .setup-wizard, [role="dialog"], .tour-offer').forEach((m) => { m.hidden = true; });
                  HX.setView ? HX.setView('session') : (HX.S.ui.view = 'session', HX.emit('view', 'session'));
                }""")
                page.wait_for_timeout(400)
                # Open More ▾ at 768x1024
                page.evaluate("() => { const b = document.getElementById('btnTransportMore'); if (b) b.click(); }")
                page.wait_for_timeout(200)

                measure_js = r"""() => {
                  const vw = window.innerWidth, vh = window.innerHeight;
                  const pop = document.getElementById('transportPop');
                  const btn = document.getElementById('btnTransportMore');
                  if (!pop) return { vw, vh, open: false };
                  const open = !pop.hidden && getComputedStyle(pop).display !== 'none';
                  const pr = pop.getBoundingClientRect();
                  const br = btn ? btn.getBoundingClientRect() : null;
                  return {
                    vw, vh, open,
                    ariaExpanded: btn ? btn.getAttribute('aria-expanded') : null,
                    left: Math.round(pr.left), right: Math.round(pr.right),
                    top: Math.round(pr.top), bottom: Math.round(pr.bottom),
                    w: Math.round(pr.width), h: Math.round(pr.height),
                    btnLeft: br ? Math.round(br.left) : null,
                    btnRight: br ? Math.round(br.right) : null,
                  };
                }"""

                steps = [
                    ("start_768x1024", None),
                    ("rotate_390x844", (390, 844)),
                    ("rotate_back_768x1024", (768, 1024)),
                    ("rotate_landscape_844x390", (844, 390)),
                    ("rotate_phone_390x844_again", (390, 844)),
                ]
                for label, vp in steps:
                    if vp is not None:
                        page.set_viewport_size({"width": vp[0], "height": vp[1]})
                        page.evaluate("() => window.dispatchEvent(new Event('orientationchange'))")
                        page.wait_for_timeout(350)
                    m = page.evaluate(measure_js)
                    if label == "start_768x1024":
                        self.assertTrue(m["open"], f"{label}: #transportPop should be open initially: {m}")
                    if m["open"]:
                        self.assertGreaterEqual(m["left"], 0, f"{label}: #transportPop clipped left: {m}")
                        self.assertLessEqual(m["right"], m["vw"] + 1, f"{label}: #transportPop clipped right: {m}")
                        self.assertGreaterEqual(m["top"], 0, f"{label}: #transportPop clipped top: {m}")
                        self.assertLessEqual(m["bottom"], m["vh"] + 1, f"{label}: #transportPop clipped bottom: {m}")
                        # Must stay anchored near button unless clamped to viewport edge
                        if m["btnLeft"] is not None and m["left"] > 10 and m["right"] < m["vw"] - 10:
                            self.assertLessEqual(abs(m["left"] - m["btnLeft"]), 24, f"{label}: #transportPop detached from More button: {m}")
                ctx.close()
            finally:
                browser.close()


class TestR105FocusPreservedOnRotation(unittest.TestCase):
    """R10-5: rotating 390x844 -> 844x390 with focus on #btnPunchIn inside More preserves focus without dropping to BODY."""

    APP_JS = JS / "app.js"

    def test_r10_5_sync_transport_overflow_saves_and_restores_focus(self):
        app_js = self.APP_JS.read_text(encoding="utf-8")
        start = app_js.index("const syncTransportOverflow =")
        end = app_js.index("HX.syncTransportOverflow =", start)
        block = app_js[start:end]
        self.assertIn("activeElement", block, "R10-5: syncTransportOverflow must save document.activeElement before reparenting")
        self.assertIn("preventScroll: true", block, "R10-5: syncTransportOverflow must restore focus with { preventScroll: true }")
        self.assertIn("isConnected", block, "R10-5: only restore focus if element is still connected")

    def test_r10_5_live_rotate_390_to_844_preserves_punch_in_focus(self):
        import os
        qa_url = os.environ.get("HYPNOMIX_QA_URL", "").strip()
        if not qa_url:
            self.skipTest("Set HYPNOMIX_QA_URL for live Chrome R10-5 verification")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
                page = ctx.new_page()
                page.goto(qa_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_function("() => window.HX && HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks.length > 0", timeout=60000)
                page.evaluate(r"""() => {
                  document.querySelectorAll('[inert]').forEach((el) => el.removeAttribute('inert'));
                  document.querySelectorAll('.tour-offer button, .modal button').forEach((b) => { if (/not now|dismiss|close|skip/i.test(b.textContent || '')) b.click(); });
                  document.querySelectorAll('.modal, .setup-wizard, [role="dialog"], .tour-offer').forEach((m) => { m.hidden = true; });
                  HX.setView ? HX.setView('session') : (HX.S.ui.view = 'session', HX.emit('view', 'session'));
                }""")
                page.wait_for_timeout(400)
                page.evaluate("() => { const b = document.getElementById('btnTransportMore'); if (b) b.click(); }")
                page.wait_for_timeout(200)
                start_focus = page.evaluate(r"""() => {
                  const el = document.getElementById('btnPunchIn');
                  if (el) el.focus();
                  return { id: document.activeElement && document.activeElement.id, inPop: !!(el && el.closest('#transportPop')) };
                }""")
                self.assertEqual(start_focus["id"], "btnPunchIn", f"Failed to focus #btnPunchIn initially: {start_focus}")
                self.assertTrue(start_focus["inPop"])

                # Rotate 390x844 -> 844x390
                page.set_viewport_size({"width": 844, "height": 390})
                page.evaluate("() => window.dispatchEvent(new Event('orientationchange'))")
                page.wait_for_timeout(350)
                after_land = page.evaluate(r"""() => {
                  const el = document.getElementById('btnPunchIn');
                  return { id: document.activeElement && document.activeElement.id, tag: document.activeElement && document.activeElement.tagName, inPop: !!(el && el.closest('#transportPop')) };
                }""")
                self.assertEqual(after_land["id"], "btnPunchIn", f"R10-5: focus lost after 390x844 -> 844x390 rotation: {after_land}")

                # Rotate back 844x390 -> 390x844
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("() => window.dispatchEvent(new Event('orientationchange'))")
                page.wait_for_timeout(350)
                after_port = page.evaluate("() => ({ id: document.activeElement && document.activeElement.id, tag: document.activeElement && document.activeElement.tagName })")
                self.assertEqual(after_port["id"], "btnPunchIn", f"R10-5: focus lost after rotating back to 390x844: {after_port}")
                ctx.close()
            finally:
                browser.close()


class TestR106MoreMenuNeverOverlapsAnchor(unittest.TestCase):
    """R10-6: positionTopMenu clamps left/maxWidth before measuring height and never overlaps its anchor button at 320x568, 390x844, 768x1024."""

    APP_JS = JS / "app.js"

    def test_r10_6_position_top_menu_measures_height_after_clamping_left(self):
        app_js = self.APP_JS.read_text(encoding="utf-8")
        start = app_js.index("const positionTopMenu =")
        end = app_js.index("const repositionOpenTopMenus =", start)
        block = app_js[start:end]
        left_assign = block.index("m.pop.style.left = left + 'px'")
        height_read = block.find("getBoundingClientRect()", left_assign)
        self.assertGreater(height_read, left_assign, "R10-6: positionTopMenu must re-measure height AFTER clamping left/maxWidth")
        self.assertIn("availBelow", block, "R10-6: positionTopMenu must compute availBelow/availAbove so popover never overlaps anchor")

    def test_r10_6_live_no_anchor_overlap_at_320_390_768(self):
        import os
        qa_url = os.environ.get("HYPNOMIX_QA_URL", "").strip()
        if not qa_url:
            self.skipTest("Set HYPNOMIX_QA_URL for live Chrome R10-6 verification")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                for vw, vh in ((320, 568), (390, 844), (768, 1024)):
                    ctx = browser.new_context(viewport={"width": vw, "height": vh}, has_touch=(vw <= 600))
                    page = ctx.new_page()
                    page.goto(qa_url, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_function("() => window.HX && HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks.length > 0", timeout=60000)
                    page.evaluate(r"""() => {
                      document.querySelectorAll('[inert]').forEach((el) => el.removeAttribute('inert'));
                      document.querySelectorAll('.tour-offer button, .modal button').forEach((b) => { if (/not now|dismiss|close|skip/i.test(b.textContent || '')) b.click(); });
                      document.querySelectorAll('.modal, .setup-wizard, [role="dialog"], .tour-offer').forEach((m) => { m.hidden = true; });
                      HX.setView ? HX.setView('session') : (HX.S.ui.view = 'session', HX.emit('view', 'session'));
                    }""")
                    page.wait_for_timeout(400)
                    page.evaluate("() => { const b = document.getElementById('btnTransportMore'); if (b) b.click(); }")
                    page.wait_for_timeout(200)
                    m = page.evaluate(r"""() => {
                      const pop = document.getElementById('transportPop');
                      const btn = document.getElementById('btnTransportMore');
                      const pr = pop.getBoundingClientRect();
                      const br = btn.getBoundingClientRect();
                      const overlapY = Math.min(pr.bottom, br.bottom) - Math.max(pr.top, br.top);
                      const overlapX = Math.min(pr.right, br.right) - Math.max(pr.left, br.left);
                      return {
                        vw: window.innerWidth, vh: window.innerHeight,
                        open: !pop.hidden,
                        pop: { l: Math.round(pr.left), r: Math.round(pr.right), t: Math.round(pr.top), b: Math.round(pr.bottom), h: Math.round(pr.height) },
                        btn: { l: Math.round(br.left), r: Math.round(br.right), t: Math.round(br.top), b: Math.round(br.bottom) },
                        overlapsAnchor: overlapX > 0.5 && overlapY > 0.5,
                      };
                    }""")
                    ctx.close()
                    tag = f"{vw}x{vh}"
                    self.assertTrue(m["open"], f"{tag}: #transportPop not open: {m}")
                    self.assertGreaterEqual(m["pop"]["l"], 0, f"{tag}: #transportPop clipped left: {m}")
                    self.assertLessEqual(m["pop"]["r"], vw + 1, f"{tag}: #transportPop clipped right: {m}")
                    self.assertGreaterEqual(m["pop"]["t"], 0, f"{tag}: #transportPop clipped top: {m}")
                    self.assertLessEqual(m["pop"]["b"], vh + 1, f"{tag}: #transportPop clipped bottom: {m}")
                    self.assertFalse(m["overlapsAnchor"], f"{tag}: #transportPop overlaps More button: {m}")
            finally:
                browser.close()


class TestR115NoFocusStealOnBlur(unittest.TestCase):
    """R11-5: syncTransportOverflow restores prevFocus only when focus was actually lost (body/null/documentElement/disconnected), never stealing focus moved by a blur handler or user."""

    APP_JS = JS / "app.js"

    def test_r11_5_restores_only_when_focus_actually_lost(self):
        app_js = self.APP_JS.read_text(encoding="utf-8")
        start = app_js.index("const syncTransportOverflow =")
        end = app_js.index("HX.syncTransportOverflow =", start)
        block = app_js[start:end]
        self.assertNotIn("document.activeElement !== prevFocus", block, "R11-5: must not restore whenever activeElement !== prevFocus")
        self.assertIn("document.body", block, "R11-5: must check whether activeElement dropped to document.body/null/disconnected")
        self.assertIn("document.documentElement", block, "R11-5: must also treat documentElement as lost focus")
        self.assertIn("!curActive.isConnected", block, "R11-5: must also treat disconnected activeElement as lost focus")

    def test_r11_5_live_blur_handler_focus_not_stolen_on_rotation(self):
        import os
        qa_url = os.environ.get("HYPNOMIX_QA_URL", "").strip()
        if not qa_url:
            self.skipTest("Set HYPNOMIX_QA_URL for live Chrome R11-5 verification")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            try:
                ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
                page = ctx.new_page()
                page.goto(qa_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_function("() => window.HX && HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks.length > 0", timeout=60000)
                page.evaluate(r"""() => {
                  document.querySelectorAll('[inert]').forEach((el) => el.removeAttribute('inert'));
                  document.querySelectorAll('.tour-offer button, .modal button').forEach((b) => { if (/not now|dismiss|close|skip/i.test(b.textContent || '')) b.click(); });
                  document.querySelectorAll('.modal, .setup-wizard, [role="dialog"], .tour-offer').forEach((m) => { m.hidden = true; });
                  HX.setView ? HX.setView('session') : (HX.S.ui.view = 'session', HX.emit('view', 'session'));
                }""")
                page.wait_for_timeout(400)
                page.evaluate("() => { const b = document.getElementById('btnTransportMore'); if (b) b.click(); }")
                page.wait_for_timeout(200)
                before = page.evaluate(r"""() => {
                  const inp = document.createElement('input');
                  inp.id = 'r115ExtInput';
                  inp.type = 'text';
                  inp.style.cssText = 'position:fixed;left:4px;bottom:4px;z-index:9999;width:80px;height:24px;';
                  document.body.appendChild(inp);
                  window.__r115BlurFired = false;
                  const rec = document.getElementById('btnSessionRec');
                  rec.focus();
                  rec.addEventListener('blur', () => {
                    window.__r115BlurFired = true;
                    inp.focus();
                  }, { once: true });
                  return {
                    activeBefore: document.activeElement && document.activeElement.id,
                    popHidden: document.getElementById('transportPop').hidden,
                    recParent: rec.parentElement && rec.parentElement.className,
                  };
                }""")
                self.assertEqual(before["activeBefore"], "btnSessionRec", f"R11-5: failed to focus #btnSessionRec before rotation: {before}")
                page.set_viewport_size({"width": 844, "height": 390})
                page.evaluate("() => window.dispatchEvent(new Event('orientationchange'))")
                page.wait_for_timeout(350)
                m = page.evaluate("() => ({ blurFired: !!window.__r115BlurFired, activeId: document.activeElement && document.activeElement.id, recParentAfter: document.getElementById('btnSessionRec').parentElement.id })")
                ctx.close()
            finally:
                browser.close()
        self.assertTrue(m["blurFired"], f"R11-5: expected blur handler to fire on reparenting #btnSessionRec: {m}")
        self.assertEqual(m["activeId"], "r115ExtInput", f"R11-5: syncTransportOverflow stole focus back from blur handler target: {m}")


if __name__ == "__main__":
    unittest.main()
