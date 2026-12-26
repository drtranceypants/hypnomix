"""Tests for HypnoMix 1.1.1 Session View fixes:
- Goal A3: Saved scene names restored after session reopen (scene/list + S.session.path before session emit).
- R11-1 [HIGH]: HX.historyIdle() bounded deadline + HX.commit watchdog timeout unblocking undo/redo.
- R11-2 [MEDIUM]: Single-tab sequential & queued structural edits with Engine 0.5.0 fresh regionIds,
                  HX.cueSetClip sync, and session-switch scene-count reset (while preserving real multi-tab drift refusal).
- R11-3 [MEDIUM]: Cmd+Z / Cmd+Shift+Z and HX.undo / HX.redo guarded while HX.dragging is true.
- R11-6 [LOW]: withLocalStorageGridLock monotonic heartbeat + performance.now() expiry immune to wall-clock skew.
- Optimistic clip/scene launch (<50ms visual .queued feedback, never optimistic .playing, immediate refusal rollback).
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


def _run_node(case, script: str, timeout: int = 25) -> dict:
    node = shutil.which("node")
    if not node:
        case.skipTest("node not on PATH")
    proc = subprocess.run(
        [node, "-e", script, str(JS / "store.js"), str(JS / "cues.js"), str(JS / "clips.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(timeout),
    )
    case.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    return json.loads(lines[-1])


BASE_DOM_JS = r"""
const fs = require('fs');
const vm = require('vm');
const { performance } = require('perf_hooks');

class El {
  constructor(tag) {
    this.tagName = String(tag || 'div').toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.dataset = {};
    this.style = {
      setProperty(k, v) { this[k] = v; },
      removeProperty(k) { delete this[k]; },
      getPropertyValue(k) { return this[k] || ''; },
    };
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
  get className() { return Array.from(this._classes).join(' '); }
  set className(v) { this._classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => this._classes.add(c)); }
  get textContent() {
    if (!this.children.length) return this._text;
    return this._text + this.children.map((c) => c.textContent).join('');
  }
  set textContent(v) { this.children = []; this._text = String(v); }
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
      if (n.isFragment) { this.append(...n.children.slice()); continue; }
      if (n.parentNode) n.remove();
      n.parentNode = this;
      this.children.push(n);
      if (this.tagName === 'SELECT' && n.tagName === 'OPTION' && n.selected) this.value = n.value;
    }
  }
  appendChild(n) { this.append(n); return n; }
  replaceChildren(...nodes) { this.innerHTML = ''; this.append(...nodes); }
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
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(ev, fn) { (this.listeners[ev] || (this.listeners[ev] = [])).push(fn); }
  removeEventListener(ev, fn) {
    const arr = this.listeners[ev];
    if (!arr) return;
    const i = arr.indexOf(fn);
    if (i >= 0) arr.splice(i, 1);
  }
  contains(node) {
    if (node === this) return true;
    return this.children.some((c) => c.contains(node));
  }
  matches(sel) {
    if (!sel) return false;
    return sel.split(',').some((part) => {
      const s = part.trim();
      if (!s) return false;
      if (s.startsWith('#')) return this.id === s.slice(1);
      if (s.startsWith('.')) return s.slice(1).split('.').every((c) => this._classes.has(c));
      const m = s.match(/^([a-z0-9]+)?((?:\.[a-z0-9_-]+)*)$/i);
      if (m) {
        if (m[1] && this.tagName !== m[1].toUpperCase()) return false;
        if (m[2]) return m[2].slice(1).split('.').every((c) => this._classes.has(c));
        return true;
      }
      return false;
    });
  }
  closest(sel) {
    for (let cur = this; cur; cur = cur.parentNode) if (cur.matches(sel)) return cur;
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => {
      for (const c of n.children) {
        if (c.matches(sel)) out.push(c);
        walk(c);
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  focus() {}
  scrollIntoView() {}
  getBoundingClientRect() { return { left: 0, top: 0, width: 120, height: 32, right: 120, bottom: 32 }; }
}

function makeH() {
  return function h(spec, attrs, ...children) {
    const parts = String(spec || 'div').split('.');
    const el = new El(parts[0] || 'div');
    parts.slice(1).forEach((c) => c && el.classList.add(c));
    if (attrs && typeof attrs === 'object') {
      for (const [k, v] of Object.entries(attrs)) {
        if (v == null || v === false) continue;
        if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
        else el.setAttribute(k, v === true ? '' : String(v));
      }
    }
    el.append(...children);
    return el;
  };
}
"""


class TestV111SessionViewFixes(unittest.TestCase):
    def test_a3_saved_scene_names_reopen_engine_scene_list_and_session_path(self):
        """Goal A3: Reopening a session restores saved scene names via engine scene/list
        and sets S.session.path before emitting 'session' so localStorage key never drifts."""
        out = _run_node(
            self,
            BASE_DOM_JS
            + r"""
const [storePath, cuesPath, clipsPath] = process.argv.slice(1);
const storeSrc = fs.readFileSync(storePath, 'utf8');
const cuesSrc = fs.readFileSync(cuesPath, 'utf8');
const clipsSrc = fs.readFileSync(clipsPath, 'utf8');

const storageMap = new Map();
const storage = {
  getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
  setItem: (k, v) => storageMap.set(k, String(v)),
  removeItem: (k) => storageMap.delete(k),
  get length() { return storageMap.size; },
  key: (i) => Array.from(storageMap.keys())[i] || null,
};

let currentSession = 'A';
const engineScenesBySession = {
  A: [
    { index: 0, name: 'Intro', customName: 'Intro' },
    { index: 1, name: 'Verse 128 BPM', customName: 'Verse 128 BPM' },
    { index: 2, name: 'Chorus', customName: 'Chorus' },
    { index: 3, name: 'Scene 4', customName: null },
  ],
  B: [
    { index: 0, name: 'Scene 1', customName: null },
    { index: 1, name: 'Scene 2', customName: null },
    { index: 2, name: 'Scene 3', customName: null },
    { index: 3, name: 'Scene 4', customName: null },
  ],
};
const sessionPaths = {
  A: '/tmp/sessions/SongA/SongA.ardour',
  B: '/tmp/sessions/SongB/SongB.ardour',
};
let sceneListCalls = 0;

function makeCtx() {
  const listeners = {};
  const viewSession = new El('div'); viewSession.id = 'viewSession';
  const sesGrid = new El('div'); sesGrid.id = 'sesGrid';
  const sesStrip = new El('div'); sesStrip.id = 'sesStrip';
  const sesBar = new El('div'); sesBar.id = 'sesBar';
  const btnBta = new El('button'); btnBta.id = 'btnBackToArr';
  viewSession.append(sesBar, sesGrid, sesStrip);
  const byId = { viewSession, sesGrid, sesStrip, sesBar, btnBackToArr: btnBta };

  let pathSeenInSessionEvent = null;
  const HX = {
    h: makeH(),
    S: {
      session: { name: 'Init', tempo: 120, sampleRate: 48000, meter: [4, 4], lengthBeats: 64, tracks: [], returns: [], master: { id: 'm', name: 'Master', isMaster: true, meter: { l: -100, r: -100, pk: -100 } }, loop: { on: false, start: 0, end: 16 } },
      scenes: [],
      launched: {},
      history: [],
      future: [],
      ui: { view: 'session', trackId: 't1', clipId: null, trackSel: [] },
    },
    T: { playing: false, rec: false, stopBeat: 0, anchorBeat: 0, anchorT: 0 },
    pos: () => 0,
    $: (sel) => byId[String(sel || '').replace(/^#/, '')] || null,
    on: (ev, fn) => { (listeners[ev] || (listeners[ev] = [])).push(fn); },
    emit: (ev, data) => { (listeners[ev] || []).forEach((fn) => fn(data)); },
    onFrame: () => {},
    toast: () => {},
    log: () => {},
    info: () => {},
    prefs: { get: (_, d) => d, set: () => {} },
    clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
    dbToY: () => 0.5, yToDb: () => 0, fmtDb: () => '0.0', fmtPan: () => 'C',
    meterDb: () => -60, markHeld: () => {}, dragY: () => {},
    isInternalSidechainSend: () => false,
    applyRainbowTrackColors: () => {},
    regionToClip: (g) => ({ id: g.regionId, name: g.name, start: 0, len: 4 }),
    buildScenes: () => [],
    makeMockSession: () => ({
      name: 'Mock', tempo: 120, sampleRate: 48000, meter: [4, 4], lengthBeats: 64,
      tracks: [], returns: [], master: null, sections: [], locators: [], snapshots: [],
      loop: { on: false, start: 0, end: 16 },
    }),
    enginePid: 12345,
    engineSessionPath: sessionPaths[currentSession],
    mcp: {
      connected: true,
      has: (name) => ['cue_list', 'cue_launch', 'cue_stop', 'scene_launch', 'cue_set_clip', 'cue_set_props', 'scene/list', 'scene/rename', 'markers_list'].includes(name),
      sessionInfo: async () => ({ sessionName: currentSession === 'A' ? 'SongA' : 'SongB', sampleRate: 48000, tempoBpm: 120 }),
      tracksList: async () => ({ tracks: [{ id: 't1', name: 'Drums', type: 'audio_track' }] }),
      trackInfo: async () => ({ fader: { db: 0 }, pan: { position: 0.5 }, mute: false, solo: false, recEnabled: false, sends: [], plugins: [] }),
      trackRegions: async () => ({ regions: [{ regionId: 'r1', name: 'Kick' }] }),
      call: async (name, args) => {
        if (name === 'markers_list') return { markers: [] };
        if (name === 'scene/list') {
          sceneListCalls++;
          return { count: 16, scenes: engineScenesBySession[currentSession].map((s) => Object.assign({}, s)) };
        }
        if (name === 'scene/rename') {
          const list = engineScenesBySession[currentSession];
          const item = list.find((s) => s.index === args.index);
          const isAuto = /^Scene\s+\d+$/i.test(String(args.name || '').trim());
          if (item) { item.name = args.name; item.customName = isAuto ? null : args.name; }
          return { index: args.index, name: args.name, changed: true };
        }
        if (name === 'cue_list') {
          return {
            rolling: false, sample: 0, sampleRate: 48000, scenes: 16,
            tracks: [{
              trackId: 't1', name: 'Drums', dataType: 'audio', playingSlot: -1,
              slots: [{ slot: 0, empty: false, name: 'Kick', regionId: 'r1', state: 'stopped', queued: false, quantize: 'bar', launchStyle: 'retrigger' }],
            }],
          };
        }
        return { ok: true };
      },
    },
  };
  HX.on('session', () => { pathSeenInSessionEvent = HX.S.session && HX.S.session.path; });
  const doc = {
    body: new El('body'), documentElement: new El('html'),
    head: { appendChild: () => {} },
    getElementById: (id) => byId[id] || null,
    querySelector: () => null, querySelectorAll: () => [],
    createElement: (tag) => new El(tag),
    createDocumentFragment: () => Object.assign(new El('frag'), { isFragment: true }),
    addEventListener: () => {}, removeEventListener: () => {},
  };
  const win = { HX, localStorage: storage, addEventListener: () => {}, removeEventListener: () => {}, innerWidth: 1200 };
  const ctx = vm.createContext({
    window: win, document: doc, localStorage: storage, performance, navigator: {},
    setTimeout, clearTimeout, setInterval, clearInterval, queueMicrotask,
    requestAnimationFrame: (fn) => setTimeout(fn, 0),
    Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
  });
  vm.runInContext(storeSrc, ctx);
  HX.S.session = {
    name: 'Init', tempo: 120, sampleRate: 48000, meter: [4, 4], lengthBeats: 64,
    tracks: [], returns: [], master: { id: 'm', name: 'Master', isMaster: true, meter: { l: -100, r: -100, pk: -100 } },
    loop: { on: false, start: 0, end: 16 },
  };
  HX.S.ui.view = 'session';
  vm.runInContext(cuesSrc, ctx);
  vm.runInContext(clipsSrc, ctx);
  HX.mountSession();
  const readDomSceneNames = () => viewSession.querySelectorAll('.scene-name').slice(0, 4).map((el) => el.textContent);
  return { HX, readDomSceneNames, getPathSeenInSessionEvent: () => pathSeenInSessionEvent };
}

(async () => {
  /* Fresh browser / empty localStorage opens SongA which has saved scene names in engine scene/list */
  storageMap.clear();
  const env = makeCtx();
  await env.HX.loadFromEngine();
  await new Promise((r) => setTimeout(r, 80));
  const namesAfterOpenA = env.readDomSceneNames();
  const pathSeenA = env.getPathSeenInSessionEvent();

  /* Switch to SongB (default scene names) */
  currentSession = 'B';
  env.HX.engineSessionPath = sessionPaths.B;
  await env.HX.loadFromEngine();
  await new Promise((r) => setTimeout(r, 80));
  const namesAfterSwitchB = env.readDomSceneNames();

  /* Reopen SongA with cleared localStorage (simulating reopen in fresh window/after restart) */
  storageMap.clear();
  currentSession = 'A';
  env.HX.engineSessionPath = sessionPaths.A;
  await env.HX.loadFromEngine();
  await new Promise((r) => setTimeout(r, 80));
  const namesAfterReopenA = env.readDomSceneNames();

  console.log(JSON.stringify({
    sceneListCalls,
    pathSeenA,
    expectedPathA: sessionPaths.A,
    namesAfterOpenA,
    namesAfterSwitchB,
    namesAfterReopenA,
  }));
  process.exit(0);
})();
""",
        )
        self.assertGreaterEqual(out["sceneListCalls"], 3, f"Expected scene/list calls on open/switch/reopen: {out}")
        self.assertEqual(out["pathSeenA"], out["expectedPathA"], "S.session.path must be set before HX.emit('session')")
        self.assertEqual(out["namesAfterOpenA"], ["Intro", "Verse 128 BPM", "Chorus", "Scene 4"])
        self.assertEqual(out["namesAfterSwitchB"], ["Scene 1", "Scene 2", "Scene 3", "Scene 4"])
        self.assertEqual(out["namesAfterReopenA"], ["Intro", "Verse 128 BPM", "Chorus", "Scene 4"])

    def test_r11_1_history_idle_bounded_and_hung_commit_never_wedges_or_reorders(self):
        """R11-1 [HIGH] + R12-1 [HIGH]: HX.historyIdle(), HX.undo(), and HX.redo() are strictly
        bounded by deadline on a hung commit and refuse cleanly instead of hanging OR reordering
        ahead of an in-flight forward op (and never prematurely revert an in-flight edit)."""
        out = _run_node(
            self,
            BASE_DOM_JS
            + r"""
const [storePath] = process.argv.slice(1);
const storeSrc = fs.readFileSync(storePath, 'utf8');

const listeners = {};
const toasts = [];
let hangNextMute = false;
const sentOps = [];

const t1 = { id: 't1', name: 'Drums', kind: 'audio', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, sends: [], devices: [], clips: [], real: true };
const HX = {
  S: {
    session: { name: 'R11-1', tempo: 120, sampleRate: 48000, tracks: [t1], returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, pan: 0, mute: false } },
    history: [], future: [], ui: { trackId: 't1', clipId: null, trackSel: [] },
  },
  on: (ev, fn) => { (listeners[ev] || (listeners[ev] = [])).push(fn); },
  emit: (ev, d) => { (listeners[ev] || []).forEach((fn) => fn(d)); },
  toast: (msg) => toasts.push(String(msg)),
  log: () => {},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  mcp: { connected: true, has: () => true },
  liveEngine: {
    ref: () => null,
    touch: () => {},
    afterChange: () => {},
    send: (op, val) => {
      sentOps.push({ param: op.param, val });
      if (op.param === 'mute' && hangNextMute) {
        hangNextMute = false;
        return new Promise(() => {}); /* never resolves */
      }
      return Promise.resolve({ ok: true });
    },
  },
};
const ctx = vm.createContext({
  window: { HX }, document: { body: { style: {} } }, performance,
  setTimeout, clearTimeout, setInterval, clearInterval,
  Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
});
vm.runInContext(storeSrc, ctx);
HX.S.session = { name: 'R11-1', tempo: 120, sampleRate: 48000, tracks: [t1], returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, pan: 0, mute: false } };
HX.S.ui.trackId = 't1';
(async () => {
  await HX.edit({ trackId: 't1', param: 'fader' }, -6, 'Set -6');

  HX.CUE_EDIT_TIMEOUT_MS = 50;
  HX._historyIdleTimeoutMs = 70;
  hangNextMute = true;
  HX.edit({ trackId: 't1', param: 'mute' }, true, 'Hung Mute');

  const tIdle0 = performance.now();
  const idleRace = await Promise.race([
    HX.historyIdle({ maxWaitMs: 35 }).then((v) => ({ status: 'SETTLED', idle: v })),
    new Promise((r) => setTimeout(() => r({ status: 'STUCK' }), 250)),
  ]);
  const dtIdle = Math.round(performance.now() - tIdle0);

  /* Undo and Redo must settle within deadline (never hang), refuse cleanly, and NOT reorder ahead of hung mute */
  const tUndo0 = performance.now();
  const undoRace = await Promise.race([
    HX.undo().then((v) => ({ status: 'SETTLED', res: v })),
    new Promise((r) => setTimeout(() => r({ status: 'STUCK' }), 300)),
  ]);
  const dtUndo = Math.round(performance.now() - tUndo0);

  const redoRace = await Promise.race([
    HX.redo().then((v) => ({ status: 'SETTLED', res: v })),
    new Promise((r) => setTimeout(() => r({ status: 'STUCK' }), 300)),
  ]);

  /* Wait past old 50ms watchdog and confirm hung edit was NOT prematurely reverted or dropped */
  await new Promise((r) => setTimeout(r, 80));

  console.log(JSON.stringify({
    idleRace, dtIdle, undoRace, dtUndo, redoRace,
    muteNow: t1.mute,
    faderNow: t1.faderDb,
    histLabels: HX.S.history.map((e) => e.label),
    sentOps,
    toasts,
  }));
  process.exit(0);
})();
""",
        )
        self.assertEqual(out["idleRace"]["status"], "SETTLED", f"HX.historyIdle must not hang: {out}")
        self.assertFalse(out["idleRace"]["idle"], f"HX.historyIdle must report false when work is still in flight: {out}")
        self.assertLess(out["dtIdle"], 180, f"HX.historyIdle should respect maxWaitMs: {out}")
        self.assertEqual(out["undoRace"]["status"], "SETTLED", f"HX.undo must settle at deadline: {out}")
        self.assertFalse(out["undoRace"]["res"], f"HX.undo must refuse while forward commit is still in flight: {out}")
        self.assertLess(out["dtUndo"], 250, f"HX.undo must respect historyIdle deadline: {out}")
        self.assertEqual(out["redoRace"]["status"], "SETTLED", f"HX.redo must settle at deadline: {out}")
        self.assertFalse(out["redoRace"]["res"], f"HX.redo must refuse while forward commit is still in flight: {out}")
        self.assertTrue(out["muteNow"], f"In-flight mute must NOT be prematurely reverted: {out}")
        self.assertEqual(out["faderNow"], -6, f"Undo must NOT have reordered ahead of hung commit: {out}")
        self.assertEqual(out["histLabels"], ["Set -6", "Hung Mute"], f"In-flight commit must stay in history: {out}")
        self.assertEqual(out["sentOps"], [{"param": "fader", "val": -6}, {"param": "mute", "val": True}])

    def test_undo_and_redo_pressed_quickly_take_one_step_each(self):
        """Four presses before the first Undo is through take four steps back, in order; none is refused and lost."""
        out = _run_node(self, BASE_DOM_JS + r"""
const toasts = [], order = [];
const t1 = { id: 't1', name: 'Drums', kind: 'audio', faderDb: 0, sends: [], devices: [], clips: [], real: true };
let pos = 4;
const HX = {
  S: { history: [], future: [], ui: { trackId: 't1', trackSel: [] } },
  on() {}, emit() {}, log() {}, toast: (m) => toasts.push(String(m)),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  mcp: { connected: true, has: () => true },
  opHandlers: { regionMove: { get: () => pos, apply: (op, v) => { pos = v; }, send: async () => ({ ok: true }) } },
  engineUndoOp: (o) => o && o.param === 'regionMove',
  engineUndo: async (entry, dir) => { order.push(dir + ' ' + entry.label); await new Promise((r) => setTimeout(r, 8)); pos = dir === 'undo' ? entry.ops[0].before : entry.ops[0].after; return true; },
  afterEngineOps: async () => {},
  liveEngine: { ref: () => null, touch() {}, afterChange() {}, send: async () => ({ ok: true }) },
};
const ctx = vm.createContext({ window: { HX }, document: { body: { style: {} } }, performance, setTimeout, clearTimeout, setInterval, clearInterval, console });
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
HX.S.session = { name: 'Quick', tempo: 120, sampleRate: 48000, tracks: [t1], returns: [], master: { id: 'm', name: 'Master', isMaster: true } };
(async () => {
  for (let i = 0; i < 4; i++) await HX.commit('Move ' + i, [{ trackId: 't1', param: 'regionMove', key: 'c', before: 4 + i, after: 5 + i }]);
  await Promise.all([HX.undo(), HX.undo(), HX.undo(), HX.undo()]);
  const back = { pos, history: HX.S.history.length };
  HX.redo(); await new Promise((r) => setTimeout(r, 2));          // the second and third while the first is on its way
  await Promise.all([HX.redo(), HX.redo()]);
  console.log(JSON.stringify({ back, pos, history: HX.S.history.length, order, refused: toasts.filter((t) => /Still waiting/.test(t)).length }));
})();
""")
        self.assertEqual(out["back"], {"pos": 4, "history": 0}, out)
        self.assertEqual((out["pos"], out["history"], out["refused"]), (7, 3, 0), out)
        self.assertEqual(out["order"], ["undo Move 3", "undo Move 2", "undo Move 1", "undo Move 0", "redo Move 0", "redo Move 1", "redo Move 2"])

    def test_a_held_undo_key_does_not_pile_up_steps(self):
        """Key repeats while a step is still on its way are left out, so letting go of the key stops at once."""
        app = (JS / "app.js").read_text(encoding="utf-8")
        for name in ("undo", "redo"):
            handler = app.split("if (act('%s')) {" % name)[1].split("return HX.%s();" % name)[0]
            self.assertIn("e.repeat && HX.editBusy && HX.editBusy()", handler)

    def test_r12_1_slow_via_engine_commit_late_success_late_failure_and_undo_order(self):
        """R12-1 [HIGH]: Slow viaEngine commits (e.g. >10s region move / plug-in load) must NEVER
        prematurely revert or drop from history; late success reconciles via afterEngineOps, late
        failure reverts + drops + reconciles, and undo pressed mid-flight waits or refuses without
        ever reordering ahead of the in-flight forward op."""
        out = _run_node(
            self,
            BASE_DOM_JS
            + r"""
const [storePath] = process.argv.slice(1);
const storeSrc = fs.readFileSync(storePath, 'utf8');

const listeners = {};
const toasts = [];
const afterEngineCalls = [];
const engineUndoCalls = [];
const sentLog = [];
const pendingResolvers = [];

let regionPos = 100;
const t1 = { id: 't1', name: 'Drums', kind: 'audio', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, sends: [], devices: [], clips: [], real: true };

const HX = {
  S: {
    session: { name: 'R12-1', tempo: 120, sampleRate: 48000, tracks: [t1], returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, pan: 0, mute: false } },
    history: [], future: [], ui: { trackId: 't1', clipId: null, trackSel: [] },
  },
  on: (ev, fn) => { (listeners[ev] || (listeners[ev] = [])).push(fn); },
  emit: (ev, d) => { (listeners[ev] || []).forEach((fn) => fn(d)); },
  toast: (msg) => toasts.push(String(msg)),
  log: () => {},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  mcp: { connected: true, has: () => true },
  opHandlers: {
    regionMove: {
      get: () => regionPos,
      apply: (op, v) => { regionPos = v; },
      send: (op, v) => {
        sentLog.push('regionMove:' + v);
        return new Promise((resolve, reject) => {
          pendingResolvers.push({ v, resolve, reject });
        });
      },
    },
  },
  engineUndoOp: (o) => o && o.param === 'regionMove',
  engineUndo: async (entry, dir) => {
    engineUndoCalls.push({ label: entry.label, dir });
    for (const o of entry.ops) {
      regionPos = dir === 'undo' ? o.before : o.after;
    }
    return true;
  },
  afterEngineOps: async (ops) => {
    afterEngineCalls.push((ops || []).map((o) => ({ param: o.param, after: o.after, failed: !!o.failed })));
  },
  liveEngine: {
    ref: () => null,
    touch: () => {},
    afterChange: () => {},
    send: (op, val) => {
      sentLog.push(op.param + ':' + val);
      if (op.param === 'mute' && val === true) {
        return new Promise((resolve) => setTimeout(() => resolve({ ok: true }), 45));
      }
      return Promise.resolve({ ok: true });
    },
  },
};
const ctx = vm.createContext({
  window: { HX }, document: { body: { style: {} } }, performance,
  setTimeout, clearTimeout, setInterval, clearInterval,
  Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
});
vm.runInContext(storeSrc, ctx);
HX.S.session = { name: 'R12-1', tempo: 120, sampleRate: 48000, tracks: [t1], returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, pan: 0, mute: false } };
HX.S.ui.trackId = 't1';
(async () => {
  const keepAlive = setInterval(() => {}, 5000);
  /* Use a tiny CUE_EDIT_TIMEOUT_MS (40ms) to prove an op lasting longer (120ms) is NOT killed at 40ms */
  HX.CUE_EDIT_TIMEOUT_MS = 40;
  HX._historyIdleTimeoutMs = 55;

  /* 1. LATE SUCCESS on viaEngine regionMove */
  const moveP = HX.commit('Move region', [{ trackId: 't1', param: 'regionMove', before: 100, after: 240 }]);
  /* Press undo mid-flight while regionMove is still pending past _historyIdleTimeoutMs */
  await new Promise((r) => setTimeout(r, 10));
  const midUndoRes = await HX.undo();
  const stateAt90ms = {
    regionPos,
    hist: HX.S.history.map((e) => e.label),
    engineUndoCount: engineUndoCalls.length,
    midUndoRes,
    prematureToast: toasts.some((m) => /didn't answer/i.test(m)),
  };
  /* Now late success arrives after old watchdog would have fired */
  pendingResolvers.shift().resolve({ ok: true });
  await moveP;
  const stateAfterLateSuccess = {
    regionPos,
    hist: HX.S.history.map((e) => e.label),
    afterEngineCount: afterEngineCalls.length,
  };
  /* Now undo after completion works cleanly */
  await HX.undo();
  const stateAfterPostSuccessUndo = {
    regionPos,
    hist: HX.S.history.map((e) => e.label),
    fut: HX.S.future.map((e) => e.label),
    engineUndoCount: engineUndoCalls.length,
  };

  /* 2. LATE FAILURE on viaEngine regionMove */
  const failMoveP = HX.commit('Move region fail', [{ trackId: 't1', param: 'regionMove', before: 100, after: 360 }]);
  await new Promise((r) => setTimeout(r, 75)); /* past old 40ms timeout */
  const posBeforeLateFail = regionPos;
  const histBeforeLateFail = HX.S.history.map((e) => e.label);
  pendingResolvers.shift().reject(new Error('disk full'));
  await failMoveP;
  const stateAfterLateFail = {
    regionPos,
    hist: HX.S.history.map((e) => e.label),
    afterEngineCount: afterEngineCalls.length,
    hasRefusedToast: toasts.some((m) => /disk full/i.test(m)),
  };

  /* 3. UNDO DURING IN-FLIGHT WINDOW WHEN FORWARD OP FINISHES BEFORE DEADLINE (waits, never reorders) */
  HX._historyIdleTimeoutMs = 300;
  sentLog.length = 0;
  const slowMuteP = HX.edit({ trackId: 't1', param: 'mute' }, true, 'Slow Mute');
  await new Promise((r) => setTimeout(r, 10));
  const waitedUndoP = HX.undo();
  await Promise.all([slowMuteP, waitedUndoP]);
  const waitOrder = {
    sentLog: sentLog.slice(),
    muteFinal: t1.mute,
    histFinal: HX.S.history.map((e) => e.label),
    futFinal: HX.S.future.map((e) => e.label),
  };

  clearInterval(keepAlive);
  console.log(JSON.stringify({
    stateAt90ms,
    stateAfterLateSuccess,
    stateAfterPostSuccessUndo,
    posBeforeLateFail,
    histBeforeLateFail,
    stateAfterLateFail,
    waitOrder,
  }));
  process.exit(0);
})();
""",
        )
        # 1. Late success: NOT reverted past old 40ms timeout; mid-flight undo refused cleanly without reordering
        self.assertEqual(out["stateAt90ms"]["regionPos"], 240, f"Slow op must not revert at 40ms: {out}")
        self.assertEqual(out["stateAt90ms"]["hist"], ["Move region"], f"Slow op must stay in history: {out}")
        self.assertFalse(out["stateAt90ms"]["midUndoRes"], f"Undo past idle deadline must refuse: {out}")
        self.assertEqual(out["stateAt90ms"]["engineUndoCount"], 0, f"Undo must NOT reorder ahead of in-flight op: {out}")
        self.assertFalse(out["stateAt90ms"]["prematureToast"], f"Must not toast timeout prematurely: {out}")
        self.assertEqual(out["stateAfterLateSuccess"]["regionPos"], 240)
        self.assertEqual(out["stateAfterLateSuccess"]["hist"], ["Move region"])
        self.assertGreaterEqual(out["stateAfterLateSuccess"]["afterEngineCount"], 1, "Late success must reconcile via afterEngineOps")
        self.assertEqual(out["stateAfterPostSuccessUndo"]["regionPos"], 100)
        self.assertEqual(out["stateAfterPostSuccessUndo"]["hist"], [])
        self.assertEqual(out["stateAfterPostSuccessUndo"]["fut"], ["Move region"])
        self.assertEqual(out["stateAfterPostSuccessUndo"]["engineUndoCount"], 1)

        # 2. Late failure: kept until rejection arrives, then cleanly reverted + dropped + reconciled
        self.assertEqual(out["posBeforeLateFail"], 360, f"Op must stay applied while still in flight: {out}")
        self.assertEqual(out["histBeforeLateFail"], ["Move region fail"])
        self.assertEqual(out["stateAfterLateFail"]["regionPos"], 100, f"Late failure must revert local value: {out}")
        self.assertEqual(out["stateAfterLateFail"]["hist"], [], f"Late failure must drop entry from history: {out}")
        self.assertGreaterEqual(out["stateAfterLateFail"]["afterEngineCount"], 2, "Late failure must also reconcile via afterEngineOps")
        self.assertTrue(out["stateAfterLateFail"]["hasRefusedToast"])

        # 3. Undo pressed during in-flight window when op completes before deadline: waits, never reorders
        self.assertEqual(out["waitOrder"]["sentLog"], ["mute:true", "mute:false"], f"Undo must wait for forward op (R10-3): {out}")
        self.assertFalse(out["waitOrder"]["muteFinal"])
        self.assertEqual(out["waitOrder"]["futFinal"], ["Slow Mute"])

    def test_r12_nit_refresh_scene_names_failure_backoff(self):
        """R12 Nit: If scene/list throws, cues.js backs off retries (e.g. 5s default) instead of
        hammering scene/list on every poll, and resets backoff on session switch."""
        out = _run_node(
            self,
            BASE_DOM_JS
            + r"""
const [storePath, cuesPath] = process.argv.slice(1);
const cuesSrc = fs.readFileSync(cuesPath, 'utf8');

const listeners = {};
let sceneListCalls = 0;
let failSceneList = true;

const HX = {
  S: {
    session: { name: 'Backoff', path: '/tmp/Backoff.ardour', tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: null },
    scenes: [], launched: {}, history: [], future: [], ui: { view: 'session' },
  },
  T: { playing: false, rec: false },
  on: (ev, fn) => { (listeners[ev] || (listeners[ev] = [])).push(fn); },
  emit: (ev, d) => { (listeners[ev] || []).forEach((fn) => fn(d)); },
  $: () => null,
  toast: () => {},
  log: () => {},
  mcp: {
    connected: true,
    has: (name) => ['cue_list', 'scene/list'].includes(name),
    call: async (name) => {
      if (name === 'scene/list') {
        sceneListCalls++;
        if (failSceneList) throw new Error('temporary rpc failure');
        return { count: 4, scenes: [{ index: 0, name: 'Verse', customName: 'Verse' }] };
      }
      if (name === 'cue_list') {
        return { rolling: false, sample: 0, sampleRate: 48000, scenes: 4, tracks: [] };
      }
      return { ok: true };
    },
  },
};
const ctx = vm.createContext({
  window: { HX }, document: { body: new El('body'), hidden: false, addEventListener: () => {} }, performance,
  setTimeout, clearTimeout, setInterval, clearInterval,
  Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
});
vm.runInContext(cuesSrc, ctx);
(async () => {
  HX.cues._sceneNamesRetryMs = 70;
  /* First failure */
  await HX.cues.refreshSceneNames();
  const callsAfterFirstFail = sceneListCalls;
  /* Immediate retries during backoff window must be skipped */
  await HX.cues.refreshSceneNames();
  await HX.cues.refreshSceneNames();
  await HX.cues.refreshSceneNames();
  const callsDuringBackoff = sceneListCalls;
  /* After backoff elapses, retry runs and succeeds */
  failSceneList = false;
  await new Promise((r) => setTimeout(r, 90));
  await HX.cues.refreshSceneNames();
  const callsAfterBackoff = sceneListCalls;
  const loadedAfterBackoff = HX.cues.sceneNamesLoaded;
  const name0AfterBackoff = HX.cues.sceneNames[0] || null;

  /* Session switch resets backoff immediately */
  failSceneList = true;
  HX.emit('session');
  await HX.cues.refreshSceneNames(); /* fails -> starts 70ms backoff */
  const callsBeforeSwitch = sceneListCalls;
  failSceneList = false;
  HX.emit('session'); /* must clear backoff immediately */
  await HX.cues.refreshSceneNames();
  const callsAfterSwitch = sceneListCalls;
  const name0AfterSwitch = HX.cues.sceneNames[0] || null;

  console.log(JSON.stringify({
    callsAfterFirstFail, callsDuringBackoff, callsAfterBackoff,
    loadedAfterBackoff, name0AfterBackoff,
    callsBeforeSwitch, callsAfterSwitch, name0AfterSwitch,
  }));
  process.exit(0);
})();
""",
        )
        self.assertEqual(out["callsAfterFirstFail"], 1)
        self.assertEqual(out["callsDuringBackoff"], 1, f"Must back off instead of retrying immediately on every poll: {out}")
        self.assertEqual(out["callsAfterBackoff"], 2, f"Must retry once backoff elapses: {out}")
        self.assertTrue(out["loadedAfterBackoff"])
        self.assertEqual(out["name0AfterBackoff"], "Verse")
        self.assertEqual(out["callsAfterSwitch"], out["callsBeforeSwitch"] + 1, f"Session switch must reset backoff: {out}")
        self.assertEqual(out["name0AfterSwitch"], "Verse")

    def test_r11_2_single_tab_sequential_and_queued_edits_with_new_engine_region_ids(self):
        """R11-2 [MEDIUM]: Single-tab sequential edits, queued same-tab edits, cueSetClip->drag,
        and session scene-count switch all succeed against Engine 0.5.0 fresh regionId allocation,
        while genuine external-tab drift is still refused."""
        out = _run_node(
            self,
            BASE_DOM_JS
            + r"""
const [storePath, cuesPath, clipsPath] = process.argv.slice(1);
const cuesSrc = fs.readFileSync(cuesPath, 'utf8');
const clipsSrc = fs.readFileSync(clipsPath, 'utf8');

const storageMap = new Map();
const storage = {
  getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
  setItem: (k, v) => storageMap.set(k, String(v)),
  removeItem: (k) => storageMap.delete(k),
  get length() { return storageMap.size; },
  key: (i) => Array.from(storageMap.keys())[i] || null,
};

let nextAllocRegionId = 88200;
let engineSceneCount = 16;
const engineSlots = {
  0: { slot: 0, empty: false, name: 'Guitar A', regionId: '23341', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped', queued: false },
  1: { slot: 1, empty: false, name: 'Guitar B', regionId: '23342', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped', queued: false },
};

const listeners = {};
const toasts = [];
const viewSession = new El('div'); viewSession.id = 'viewSession';
const sesGrid = new El('div'); sesGrid.id = 'sesGrid';
const sesStrip = new El('div'); sesStrip.id = 'sesStrip';
const sesBar = new El('div'); sesBar.id = 'sesBar';
viewSession.append(sesBar, sesGrid, sesStrip);
const byId = { viewSession, sesGrid, sesStrip, sesBar };

const S = {
  session: {
    name: 'Demo Song', path: '/tmp/Demo Song.ardour', tempo: 120, sampleRate: 48000, meter: [4, 4], lengthBeats: 64,
    master: { id: 'm', name: 'Master', isMaster: true, meter: { l: -100, r: -100, pk: -100 } },
    tracks: [{ id: '23271', name: 'Guitar', kind: 'audio', real: true, color: '#e0895d', clips: [{ id: '23341', name: 'Guitar A', len: 4 }, { id: '23342', name: 'Guitar B', len: 4 }], meter: { l: -100, r: -100, pk: -100 } }],
    returns: [],
    loop: { on: false, start: 0, end: 16 },
  },
  scenes: [], launched: {}, history: [], future: [],
  ui: { view: 'session', trackId: '23271', clipId: null, trackSel: [] },
};
const HX = {
  S, h: makeH(), T: { playing: false, rec: false }, pos: () => 0,
  $: (sel) => byId[String(sel || '').replace(/^#/, '')] || null,
  on: (ev, fn) => { (listeners[ev] || (listeners[ev] = [])).push(fn); },
  emit: (ev, d) => { (listeners[ev] || []).forEach((fn) => fn(d)); },
  onFrame: () => {},
  toast: (msg) => toasts.push(String(msg)),
  log: () => {}, info: () => {},
  prefs: { get: (_, d) => d, set: () => {} },
  track: (id) => S.session.tracks.find((t) => t.id === id) || null,
  select: () => {}, isTrackSelected: () => false,
  bindDrag: () => {}, dragY: () => {}, meterDb: () => -60, fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {},
  mcp: {
    connected: true,
    timeoutMs: 15000,
    has: (t) => ['cue_list', 'cue_launch', 'cue_stop', 'scene_launch', 'cue_set_clip', 'cue_set_props'].includes(t),
    call: async (name, args) => {
      await new Promise((r) => setTimeout(r, 3));
      if (name === 'cue_set_clip') {
        if (args.clear) {
          delete engineSlots[args.slot];
          return { trackId: args.track_id, slot: args.slot, empty: true };
        }
        /* Faithful Engine 0.5.0 behavior: ALWAYS allocates a brand-new regionId! */
        const newRid = String(++nextAllocRegionId);
        const rec = {
          trackId: args.track_id, slot: args.slot, empty: false,
          name: args.name || ('Clip ' + newRid), regionId: newRid,
          beats: args.beats || 4, quantize: args.quantize || 'bar',
          launchStyle: args.launch_style || 'retrigger', state: 'stopped', queued: false,
        };
        engineSlots[args.slot] = rec;
        return Object.assign({}, rec);
      }
      if (name === 'cue_list') {
        return {
          rolling: false, sample: 0, sampleRate: 48000, scenes: engineSceneCount,
          tracks: [{
            trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1,
            slots: Object.values(engineSlots).map((s) => Object.assign({}, s)),
          }],
        };
      }
      return { ok: true };
    },
  },
};
const doc = {
  body: new El('body'), documentElement: new El('html'), head: { appendChild: () => {} },
  getElementById: (id) => byId[id] || null, querySelector: () => null, querySelectorAll: () => [],
  createElement: (tag) => new El(tag), createDocumentFragment: () => Object.assign(new El('frag'), { isFragment: true }),
  addEventListener: () => {}, removeEventListener: () => {},
};
const win = { HX, localStorage: storage, addEventListener: () => {}, removeEventListener: () => {}, innerWidth: 1200 };
const ctx = vm.createContext({
  window: win, document: doc, localStorage: storage, performance, navigator: {},
  setTimeout, clearTimeout, setInterval, clearInterval, queueMicrotask,
  requestAnimationFrame: (fn) => setTimeout(fn, 0),
  Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
});
vm.runInContext(cuesSrc, ctx);
vm.runInContext(clipsSrc, ctx);
HX.mountSession();

(async () => {
  /* Initial cue_list hydration */
  HX.cues.apply(await HX.mcp.call('cue_list', {}));
  HX._gridLockSettleMs = 4;

  /* 1. Sequential copy -> copy (Engine allocates fresh regionId on copy 1) */
  const seqCopy1 = await HX.moveOrCopySlot('23271', 0, '23271', 5, true);
  const seqCopy2 = await HX.moveOrCopySlot('23271', 1, '23271', 6, true);

  /* 2. Sequential copy -> insertScene(0) (inserts at row 1) -> deleteScene(1) (removes row 1, keeping slots 0 & 1 intact) */
  const seqIns = await HX.insertScene(0);
  const seqDel = await HX.deleteScene(1);

  /* 3. Queued back-to-back same-tab structural edits (no await between them) */
  const [q1, q2] = await Promise.all([
    HX.moveOrCopySlot('23271', 0, '23271', 2, true),
    HX.moveOrCopySlot('23271', 1, '23271', 3, true),
  ]);

  /* 4. HX.cueSetClip (cuePut/cueDrop) immediately followed by drag */
  await HX.cueSetClip('23271', 7, { regionId: '23341', props: { name: 'PutClip' } });
  const dragAfterPut = await HX.moveOrCopySlot('23271', 7, '23271', 4, false);

  /* 5. Session switch with different scene count (16 -> 8) */
  engineSceneCount = 8;
  S.session.name = 'Session8';
  S.session.path = '/tmp/Session8.ardour';
  HX.emit('session');
  HX.cues.apply(await HX.mcp.call('cue_list', {}));
  const afterSessionSwitch = await HX.moveOrCopySlot('23271', 0, '23271', 7, true);

  const falseRefusalToasts = toasts.filter((t) => /another window/i.test(t));

  /* 6. Genuine external-tab mutation MUST STILL be refused! */
  engineSlots[0] = Object.assign({}, engineSlots[0], { regionId: 'external-tab-99999', name: 'OtherTabClip' });
  const externalDriftRes = await HX.moveOrCopySlot('23271', 0, '23271', 1, true);
  const externalDriftToasted = toasts.some((t) => /another window/i.test(t));

  console.log(JSON.stringify({
    seqCopy1, seqCopy2, seqIns, seqDel, q1, q2, dragAfterPut, afterSessionSwitch,
    falseRefusalToasts, externalDriftRes, externalDriftToasted,
  }));
  process.exit(0);
})();
""",
        )
        self.assertTrue(out["seqCopy1"], f"seqCopy1 failed: {out}")
        self.assertTrue(out["seqCopy2"], f"seqCopy2 falsely refused: {out}")
        self.assertTrue(out["seqIns"], f"seqIns falsely refused: {out}")
        self.assertTrue(out["seqDel"], f"seqDel falsely refused: {out}")
        self.assertTrue(out["q1"], f"q1 failed: {out}")
        self.assertTrue(out["q2"], f"q2 falsely refused: {out}")
        self.assertTrue(out["dragAfterPut"], f"dragAfterPut falsely refused: {out}")
        self.assertTrue(out["afterSessionSwitch"], f"afterSessionSwitch falsely refused: {out}")
        self.assertEqual(out["falseRefusalToasts"], [], f"Unexpected false refusal toasts: {out}")
        self.assertFalse(out["externalDriftRes"], "Genuine external-tab drift must still be refused")
        self.assertTrue(out["externalDriftToasted"], "Genuine external-tab drift must show refusal toast")

    def test_r11_3_undo_redo_guarded_during_active_mixer_drag(self):
        """R11-3 [MEDIUM]: Calling HX.undo()/HX.redo() or Cmd+Z/Cmd+Shift+Z while HX.dragging === true
        must not undo mid-drag or commit a phantom duplicate on pointerup."""
        out = _run_node(
            self,
            BASE_DOM_JS
            + r"""
const [storePath] = process.argv.slice(1);
const storeSrc = fs.readFileSync(storePath, 'utf8');

const t1 = { id: '130', name: 'Drums', kind: 'audio', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, sends: [], devices: [], clips: [], real: false };
let dragCallbacks = null;
const HX = {
  S: {
    session: { name: 'R11-3', tempo: 120, sampleRate: 48000, tracks: [t1], returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0 } },
    history: [], future: [], ui: { trackId: '130', clipId: null, trackSel: [] },
  },
  on: () => {}, emit: () => {}, toast: () => {}, log: () => {},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  mcp: { connected: true, has: () => true },
  liveEngine: { ref: () => null, touch: () => {}, afterChange: () => {}, send: () => Promise.resolve({ ok: true }) },
  dragY: (el, onStart, onMove, onEnd) => { dragCallbacks = { onStart, onMove, onEnd }; },
};
const ctx = vm.createContext({
  window: { HX }, document: { body: { style: {} } }, performance,
  setTimeout, clearTimeout,
  Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
});
vm.runInContext(storeSrc, ctx);
HX.S.session = { name: 'R11-3', tempo: 120, sampleRate: 48000, tracks: [t1], returns: [], master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0 } };
HX.S.ui.trackId = '130';

(async () => {
  await HX.edit({ trackId: '130', param: 'fader' }, -6, 'Set Drums -6');
  await HX.edit({ trackId: '130', param: 'fader' }, 0, 'Set Drums 0');
  /* Push one redo entry by undoing once then checking redo guard too */
  await HX.undo();
  /* Now history: ['Set Drums -6'] (-6 dB), future: ['Set Drums 0'] */
  const el = new El('div');
  HX.bindDrag(el, () => ({ trackId: '130', param: 'fader' }), {
    min: -60, max: 6, sens: 0.2,
    label: (op, v) => 'Drums volume ' + v.toFixed(1) + ' dB',
  });

  /* Start drag from -6 dB, move to -4 dB, attempt undo & redo mid-drag, then return to -6 dB and release */
  dragCallbacks.onStart();
  const draggingDuring = !!HX.dragging;
  dragCallbacks.onMove(10, false); /* -6 + 2 = -4 */
  await HX.undo();
  await HX.redo();
  const histMidDrag = HX.S.history.map((e) => e.label);
  const futMidDrag = HX.S.future.map((e) => e.label);
  const valMidDrag = t1.faderDb;
  dragCallbacks.onMove(-10, false); /* back to -6 */
  dragCallbacks.onEnd();

  const histAfterCancelRelease = HX.S.history.map((e) => e.label);
  const futAfterCancelRelease = HX.S.future.map((e) => e.label);

  /* Now redo works normally once drag ended */
  await HX.redo();
  const valAfterRedo = t1.faderDb;

  console.log(JSON.stringify({
    draggingDuring, histMidDrag, futMidDrag, valMidDrag,
    histAfterCancelRelease, futAfterCancelRelease, valAfterRedo,
  }));
  process.exit(0);
})();
""",
        )
        self.assertTrue(out["draggingDuring"])
        self.assertEqual(out["histMidDrag"], ["Set Drums -6"], f"Mid-drag undo must be ignored: {out}")
        self.assertEqual(out["futMidDrag"], ["Set Drums 0"], f"Mid-drag redo must be ignored: {out}")
        self.assertAlmostEqual(out["valMidDrag"], -4.0, places=3)
        self.assertEqual(out["histAfterCancelRelease"], ["Set Drums -6"])
        self.assertEqual(out["futAfterCancelRelease"], ["Set Drums 0"], "S.future must stay intact")
        self.assertEqual(out["valAfterRedo"], 0)

        # Also check app.js keydown handler guards undo/redo on HX.dragging
        app_src = (JS / "app.js").read_text(encoding="utf-8")
        self.assertRegex(
            app_src,
            r"if\s*\(\s*act\(\s*'undo'\s*\)\s*\)\s*\{[^}]*HX\.dragging[^}]*HX\.undo\(\)",
            "app.js Cmd+Z handler must guard on HX.dragging",
        )
        self.assertRegex(
            app_src,
            r"if\s*\(\s*act\(\s*'redo'\s*\)\s*\)\s*\{[^}]*HX\.dragging[^}]*HX\.redo\(\)",
            "app.js Cmd+Shift+Z handler must guard on HX.dragging",
        )

    def test_r11_6_localstorage_grid_lock_resilient_to_forward_clock_skew(self):
        """R11-6 [LOW]: withLocalStorageGridLock uses monotonic heartbeat + performance.now()
        so a +30s wall-clock skew in Tab 2 cannot break mutual exclusion with live Tab 1,
        while a dead lock (unrenewed heartbeat for ttlMs) still expires and recovers."""
        out = _run_node(
            self,
            BASE_DOM_JS
            + r"""
const [storePath, cuesPath, clipsPath] = process.argv.slice(1);
const clipsSrc = fs.readFileSync(clipsPath, 'utf8');

const sharedBacking = {};
const storageListeners = [];
function makeSharedStorage() {
  return {
    getItem: (k) => (Object.prototype.hasOwnProperty.call(sharedBacking, k) ? sharedBacking[k] : null),
    setItem: (k, v) => {
      const oldValue = sharedBacking[k] ?? null;
      sharedBacking[k] = String(v);
      storageListeners.forEach((fn) => fn({ key: k, oldValue, newValue: String(v) }));
    },
    removeItem: (k) => {
      const oldValue = sharedBacking[k] ?? null;
      delete sharedBacking[k];
      storageListeners.forEach((fn) => fn({ key: k, oldValue, newValue: null }));
    },
  };
}

let activeRpcs = 0, maxConcurrentRpcs = 0;
let engineSlots = {
  0: { slot: 0, empty: false, name: 'A', regionId: 'ra', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' },
  1: { slot: 1, empty: false, name: 'B', regionId: 'rb', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' },
};

function makeTab(label, dateSkewMs, rpcDelayMs) {
  const ls = makeSharedStorage();
  const uiSlots = JSON.parse(JSON.stringify(engineSlots));
  const toasts = [];
  const viewSession = new El('div'); viewSession.id = 'viewSession';
  const sesGrid = new El('div'); sesGrid.id = 'sesGrid';
  const sesStrip = new El('div'); sesStrip.id = 'sesStrip';
  const sesBar = new El('div'); sesBar.id = 'sesBar';
  viewSession.append(sesBar, sesGrid, sesStrip);
  const byId = { viewSession, sesGrid, sesStrip, sesBar };
  const S = {
    session: {
      id: 'skew-' + label, name: 'Skew', tempo: 120, meter: [4, 4], sampleRate: 48000,
      master: { id: 'm', name: 'Master', isMaster: true, meter: { l: -100, r: -100, pk: -100 } },
      tracks: [{ id: '23271', name: 'Guitar', kind: 'audio', real: true, color: '#e0895d', clips: [], meter: { l: -100, r: -100, pk: -100 } }],
    },
    scenes: [], launched: {}, history: [], future: [],
    ui: { view: 'session', trackId: '23271', clipId: null },
  };
  const HX = {
    S, h: makeH(), T: { playing: false }, pos: () => 0,
    $: (sel) => byId[String(sel || '').replace(/^#/, '')] || null,
    prefs: { get: (_, d) => d, set: () => {} },
    cues: {
      available: () => true, rolling: false, rows: 8, sr: 48000, sample: 0,
      columns: () => S.session.tracks,
      tracks: { '23271': { trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: uiSlots } },
      slot: (tid, n) => (tid === '23271' ? uiSlots[n] || null : null),
      apply: (r) => {
        const tr = r && r.tracks && r.tracks[0];
        if (!tr) return;
        for (const k of Object.keys(uiSlots)) delete uiSlots[k];
        (tr.slots || []).forEach((s) => { if (!s.empty) uiSlots[s.slot] = Object.assign({}, s); });
      },
      kick: () => {},
    },
    cueSetClip: async (tid, n, src) => {
      activeRpcs++;
      if (activeRpcs > maxConcurrentRpcs) maxConcurrentRpcs = activeRpcs;
      await new Promise((r) => setTimeout(r, rpcDelayMs));
      if (src && src.clear) delete engineSlots[n];
      else engineSlots[n] = { slot: n, empty: false, name: (src.props && src.props.name) || 'Clip', regionId: src.regionId || 'x', beats: 4, quantize: 'bar', launchStyle: 'retrigger', state: 'stopped' };
      activeRpcs--;
      return { ok: true };
    },
    mcp: {
      connected: true,
      has: (t) => ['cue_list', 'cue_set_props', 'cue_launch', 'cue_stop'].includes(t),
      call: async (name) => {
        if (name === 'cue_list') {
          return {
            rolling: false, sample: 0, sampleRate: 48000, scenes: 8,
            tracks: [{ trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: -1, slots: Object.values(engineSlots).map((s) => Object.assign({}, s)) }],
          };
        }
        return { ok: true };
      },
    },
    backToArrangement: async () => ({ ok: true }),
    select: () => {}, launch: () => {}, launchScene: () => {}, stopTrackClip: () => {},
    on: () => {}, emit: () => {}, onFrame: () => {}, bindDrag: () => {}, dragY: () => {},
    meterDb: () => -60, isTrackSelected: () => false,
    track: (id) => S.session.tracks.find((t) => t.id === id) || null,
    fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {},
    toast: (msg) => toasts.push(String(msg)), info: () => {},
  };
  const RealDate = Date;
  function SkewedDate(...args) { return new RealDate(...args); }
  SkewedDate.now = () => RealDate.now() + dateSkewMs;
  SkewedDate.UTC = RealDate.UTC;
  SkewedDate.parse = RealDate.parse;
  SkewedDate.prototype = RealDate.prototype;

  const win = {
    HX, localStorage: ls,
    addEventListener: (ev, fn) => { if (ev === 'storage') storageListeners.push(fn); },
    removeEventListener: (ev, fn) => { const i = storageListeners.indexOf(fn); if (i >= 0) storageListeners.splice(i, 1); },
  };
  const doc = {
    body: new El('body'), documentElement: new El('html'), head: { appendChild: () => {} },
    getElementById: (id) => byId[id] || null, querySelector: () => null, querySelectorAll: () => [],
    createElement: (tag) => new El(tag), createDocumentFragment: () => Object.assign(new El('frag'), { isFragment: true }),
    addEventListener: () => {}, removeEventListener: () => {},
  };
  const ctx = vm.createContext({
    window: win, document: doc, localStorage: ls, performance, navigator: {},
    Date: SkewedDate,
    setTimeout, clearTimeout, setInterval, clearInterval, queueMicrotask,
    requestAnimationFrame: (fn) => setTimeout(fn, 0),
    Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Error, RegExp, console,
  });
  vm.runInContext(clipsSrc, ctx);
  HX.mountSession();
  HX._gridLockTtlMs = 210;
  HX._gridLockWaitMs = 900;
  HX._gridLockSettleMs = 8;
  return { HX, toasts };
}

(async () => {
  const tab1 = makeTab('T1', 0, 320);
  const tab2 = makeTab('T2', 30000, 10); /* +30s forward clock skew (> 12s TTL)! */

  const p1 = tab1.HX.moveOrCopySlot('23271', 0, '23271', 4, true);
  await new Promise((r) => setTimeout(r, 70));
  const lockMid = sharedBacking['hx.gridEditLock'] ? JSON.parse(sharedBacking['hx.gridEditLock']) : null;
  const p2 = tab2.HX.moveOrCopySlot('23271', 1, '23271', 4, true);
  const [r1, r2] = await Promise.all([p1, p2]);

  /* Stale dead-tab lock (heartbeat never increments) must still expire after ttlMs on monotonic clock */
  sharedBacking['hx.gridEditLock'] = JSON.stringify({ owner: 'dead-tab', hb: 1, expiresAt: Date.now() + 60000 });
  tab1.HX.cues.apply(await tab1.HX.mcp.call('cue_list', {}));
  const tStale0 = performance.now();
  const rStale = await tab1.HX.moveOrCopySlot('23271', 0, '23271', 5, true);
  const dtStale = Math.round(performance.now() - tStale0);

  console.log(JSON.stringify({
    maxConcurrentRpcs, r1, r2, hasHb: !!(lockMid && typeof lockMid.hb === 'number'),
    rStale, dtStale,
  }));
  process.exit(0);
})();
""",
        )
        self.assertTrue(out["hasHb"], f"Lock payload must carry numeric heartbeat hb: {out}")
        self.assertEqual(out["maxConcurrentRpcs"], 1, f"Clock-skewed Tab 2 overlapped Tab 1: {out}")
        self.assertTrue(out["r1"])
        self.assertFalse(out["r2"], "Tab 2 targeting same slot 4 must refuse after Tab 1 finishes")
        self.assertTrue(out["rStale"], f"Stale unrenewed lock must still expire and recover: {out}")
        self.assertGreaterEqual(out["dtStale"], 150, f"Stale lock must wait full monotonic ttlMs before expiry: {out}")

    def test_optimistic_queued_clip_and_scene_launch_and_refusal_rollback(self):
        """Optimistic .queued visual feedback appears synchronously (<15ms) on clip & scene launch,
        NEVER shows .playing optimistically before engine confirms, and immediately rolls back on
        RPC refusal/error or authoritative stopped poll."""
        out = _run_node(
            self,
            BASE_DOM_JS
            + r"""
const [storePath, cuesPath, clipsPath] = process.argv.slice(1);
const cuesSrc = fs.readFileSync(cuesPath, 'utf8');
const clipsSrc = fs.readFileSync(clipsPath, 'utf8');

const listeners = {};
const toasts = [];
const viewSession = new El('div'); viewSession.id = 'viewSession';
const sesGrid = new El('div'); sesGrid.id = 'sesGrid';
const sesStrip = new El('div'); sesStrip.id = 'sesStrip';
const sesBar = new El('div'); sesBar.id = 'sesBar';
viewSession.append(sesBar, sesGrid, sesStrip);
const byId = { viewSession, sesGrid, sesStrip, sesBar };

const S = {
  session: {
    name: 'FastLaunch', path: '/tmp/FastLaunch.ardour', tempo: 120, sampleRate: 48000, meter: [4, 4], lengthBeats: 64,
    master: { id: 'm', name: 'Master', isMaster: true, meter: { l: -100, r: -100, pk: -100 } },
    tracks: [{ id: '23271', name: 'Guitar', kind: 'audio', real: true, color: '#e0895d', clips: [], meter: { l: -100, r: -100, pk: -100 } }],
    returns: [],
    loop: { on: false, start: 0, end: 16 },
  },
  scenes: [], launched: {}, history: [], future: [],
  ui: { view: 'session', trackId: '23271', clipId: null, trackSel: [] },
};

let launchMode = 'ok'; /* 'ok' | 'reject' | 'null' | 'silent_stopped' */
let enginePlayingSlot = -1;
const HX = {
  S, h: makeH(), T: { playing: true, rec: false }, pos: () => 0,
  $: (sel) => byId[String(sel || '').replace(/^#/, '')] || null,
  on: (ev, fn) => { (listeners[ev] || (listeners[ev] = [])).push(fn); },
  emit: (ev, d) => { (listeners[ev] || []).forEach((fn) => fn(d)); },
  onFrame: () => {},
  toast: (msg) => toasts.push(String(msg)),
  log: () => {}, info: () => {},
  prefs: { get: (_, d) => d, set: () => {} },
  track: (id) => S.session.tracks.find((t) => t.id === id) || null,
  select: () => {}, isTrackSelected: () => false,
  bindDrag: () => {}, dragY: () => {}, meterDb: () => -60, fmtDb: () => '0.0', fmtPan: () => 'C', dbToY: () => 0.5, yToDb: () => 0, markHeld: () => {},
  mcp: {
    connected: true,
    has: (t) => ['cue_list', 'cue_launch', 'cue_stop', 'scene_launch'].includes(t),
    call: async (name, args) => {
      if (name === 'cue_launch' || name === 'scene_launch') {
        await new Promise((r) => setTimeout(r, 90));
        if (launchMode === 'reject') throw new Error('Engine refused launch');
        if (launchMode === 'null') return null;
        if (launchMode === 'ok') enginePlayingSlot = name === 'scene_launch' ? args.scene : args.slot;
        return { ok: true };
      }
      if (name === 'cue_stop') {
        enginePlayingSlot = -1;
        return { ok: true };
      }
      if (name === 'cue_list') {
        return {
          rolling: true, sample: 48000, sampleRate: 48000, scenes: 8,
          tracks: [{
            trackId: '23271', name: 'Guitar', dataType: 'audio', playingSlot: enginePlayingSlot,
            slots: [
              { slot: 0, empty: false, name: 'Guitar A', regionId: 'r0', state: enginePlayingSlot === 0 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger' },
              { slot: 1, empty: false, name: 'Guitar B', regionId: 'r1', state: enginePlayingSlot === 1 ? 'running' : 'stopped', queued: false, quantize: 'none', launchStyle: 'retrigger' },
            ],
          }],
        };
      }
      return { ok: true };
    },
  },
};
const doc = {
  body: new El('body'), documentElement: new El('html'), head: { appendChild: () => {} },
  getElementById: (id) => byId[id] || null, querySelector: () => null, querySelectorAll: () => [],
  createElement: (tag) => new El(tag), createDocumentFragment: () => Object.assign(new El('frag'), { isFragment: true }),
  addEventListener: () => {}, removeEventListener: () => {},
};
const win = { HX, addEventListener: () => {}, removeEventListener: () => {}, innerWidth: 1200 };
const ctx = vm.createContext({
  window: win, document: doc, performance, navigator: {},
  setTimeout, clearTimeout, setInterval, clearInterval, queueMicrotask,
  requestAnimationFrame: (fn) => setTimeout(fn, 0),
  Promise, Object, Array, Set, Map, Number, String, Boolean, JSON, Math, Date, Error, RegExp, console,
});
vm.runInContext(cuesSrc, ctx);
vm.runInContext(clipsSrc, ctx);
HX.mountSession();

const slotEl = (n) => viewSession.querySelectorAll('.slot').find((el) => (el.dataset && el.dataset.key === '23271:' + n) || el.getAttribute('data-key') === '23271:' + n);

(async () => {
  HX.cues.apply(await HX.mcp.call('cue_list', {}));

  /* 1. Normal clip launch: immediate .queued (<15ms), NEVER .playing until engine confirms */
  launchMode = 'ok';
  const t0 = performance.now();
  const pLaunch = HX.launch('23271', 0);
  const dtQueued = performance.now() - t0;
  const s0 = slotEl(0);
  const queuedImmediately = s0.classList.contains('queued');
  const playingOptimistically = s0.classList.contains('playing');
  await pLaunch;
  await new Promise((r) => setTimeout(r, 40));
  const playingAfterConfirm = slotEl(0).classList.contains('playing');
  const queuedAfterConfirm = slotEl(0).classList.contains('queued');

  /* Stop clip cleanly */
  await HX.stopTrackClip('23271', { now: true });
  await new Promise((r) => setTimeout(r, 40));

  /* 2. Refused clip launch (RPC throws): .queued appears immediately, then MUST roll back! */
  launchMode = 'reject';
  const pFail = HX.launch('23271', 1);
  const queuedBeforeReject = slotEl(1).classList.contains('queued');
  await pFail;
  const queuedAfterReject = slotEl(1).classList.contains('queued');
  const playingAfterReject = slotEl(1).classList.contains('playing');

  /* 3. Scene launch refusal rollback */
  launchMode = 'reject';
  const pSceneFail = HX.launchScene(0);
  const sceneQueuedBeforeReject = slotEl(0).classList.contains('queued');
  const scenePlayingOptimistically = slotEl(0).classList.contains('playing');
  await pSceneFail;
  const sceneQueuedAfterReject = slotEl(0).classList.contains('queued');
  const scenePlayingAfterReject = slotEl(0).classList.contains('playing');

  /* 4. Silent engine drop (RPC returns ok, poll says stopped): .queued clears on poll */
  launchMode = 'silent_stopped';
  const pSilent = HX.launch('23271', 0);
  const queuedBeforeSilentPoll = slotEl(0).classList.contains('queued');
  await pSilent;
  await new Promise((r) => setTimeout(r, 40));
  const queuedAfterSilentPoll = slotEl(0).classList.contains('queued');
  const playingAfterSilentPoll = slotEl(0).classList.contains('playing');

  console.log(JSON.stringify({
    dtQueued, queuedImmediately, playingOptimistically,
    playingAfterConfirm, queuedAfterConfirm,
    queuedBeforeReject, queuedAfterReject, playingAfterReject,
    sceneQueuedBeforeReject, scenePlayingOptimistically, sceneQueuedAfterReject, scenePlayingAfterReject,
    queuedBeforeSilentPoll, queuedAfterSilentPoll, playingAfterSilentPoll,
  }));
  process.exit(0);
})();
""",
        )
        self.assertLess(out["dtQueued"], 25, f"Optimistic queued must be synchronous (<25ms): {out}")
        self.assertTrue(out["queuedImmediately"], f"Slot must show .queued immediately on launch: {out}")
        self.assertFalse(out["playingOptimistically"], "CRITICAL: Must NEVER show .playing optimistically!")
        self.assertTrue(out["playingAfterConfirm"], f"Slot must show .playing after engine confirms: {out}")
        self.assertFalse(out["queuedAfterConfirm"], f"Slot must clear .queued once .playing confirmed: {out}")
        self.assertTrue(out["queuedBeforeReject"])
        self.assertFalse(out["queuedAfterReject"], "Refused clip launch MUST roll back .queued immediately")
        self.assertFalse(out["playingAfterReject"], "Refused clip launch MUST NOT show .playing")
        self.assertTrue(out["sceneQueuedBeforeReject"])
        self.assertFalse(out["scenePlayingOptimistically"], "CRITICAL: Scene launch must NEVER show .playing optimistically")
        self.assertFalse(out["sceneQueuedAfterReject"], "Refused scene launch MUST roll back .queued immediately")
        self.assertFalse(out["scenePlayingAfterReject"])
        self.assertTrue(out["queuedBeforeSilentPoll"])
        self.assertFalse(out["queuedAfterSilentPoll"], "Silent engine drop MUST clear .queued on next poll")
        self.assertFalse(out["playingAfterSilentPoll"])


if __name__ == "__main__":
    unittest.main()
