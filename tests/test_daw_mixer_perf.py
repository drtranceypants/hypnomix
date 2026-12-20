"""Regression tests for HypnoMix Studio Mixer performance optimizations:
1. In-place `devOn` insert update (no full `render()` DOM wipe or sibling strip rebuild).
2. `syncTrackLatencyBadge` signature caching (no repeated `innerHTML` / `style.display` writes on `select`).
3. `syncStripGrid` reflow-safe ordering (batch removals first, single read pass, writes after reads, guarded `scrollTop`).
"""
import json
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
        check=False, timeout=_timeouts.scaled(120),
    )
    if res.returncode != 0:
        raise AssertionError(
            f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return json.loads(res.stdout)


HARNESS = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

class ClassList {
  constructor() { this._set = new Set(); }
  add(...cs) { cs.filter(Boolean).forEach((c) => this._set.add(c)); }
  remove(...cs) { cs.forEach((c) => this._set.delete(c)); }
  toggle(c, force) {
    const on = force === undefined ? !this._set.has(c) : !!force;
    if (on) this._set.add(c); else this._set.delete(c);
    return on;
  }
  contains(c) { return this._set.has(c); }
}

const gridOps = [];
let trackGridReads = false;

function makeStyle(el) {
  const props = {};
  const st = {
    setProperty(k, v) {
      props[k] = String(v);
      if (trackGridReads && el.classList.contains('mx-row')) gridOps.push('set:' + k + '=' + v);
    },
    removeProperty(k) {
      const prev = props[k] || '';
      delete props[k];
      if (trackGridReads && el.classList.contains('mx-row')) gridOps.push('remove:' + k);
      return prev;
    },
    getPropertyValue(k) { return props[k] || ''; },
  };
  let disp = '';
  Object.defineProperty(st, 'display', {
    configurable: true,
    enumerable: true,
    get() { return disp; },
    set(v) { disp = String(v); el._displayWrites = (el._displayWrites || 0) + 1; },
  });
  return st;
}

class El {
  constructor(tag) {
    this.nodeType = 1;
    this.tagName = String(tag || 'div').toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.attributes = {};
    this.dataset = {};
    this.classList = new ClassList();
    this.style = makeStyle(this);
    this.listeners = {};
    this._text = '';
    this._innerHtmlWrites = 0;
    this._displayWrites = 0;
    this._scrollTop = 0;
    this._scrollTopWrites = 0;
    this.hidden = false;
    this.disabled = false;
    this.value = '';
    this.scrollLeft = 0;
    this.clientWidth = 800;
    this._clientHeight = 620;
    this._offsetHeight = 0;
  }
  set id(v) { this._id = v; this.attributes.id = v; }
  get id() { return this._id || ''; }
  set className(v) {
    this.classList = new ClassList();
    String(v || '').split(/\s+/).filter(Boolean).forEach((c) => this.classList.add(c));
  }
  get className() { return [...this.classList._set].join(' '); }
  set textContent(v) { this._text = String(v == null ? '' : v); this.children = []; }
  get textContent() { return this._text + this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set innerHTML(v) { this._innerHtmlWrites++; this._text = String(v || ''); this.children = []; }
  get innerHTML() { return this._text; }
  set scrollTop(v) { this._scrollTopWrites++; this._scrollTop = v; }
  get scrollTop() { return this._scrollTop; }
  get clientHeight() {
    if (trackGridReads && this.classList.contains('mx')) gridOps.push('read:mh');
    return this._clientHeight;
  }
  set clientHeight(v) { this._clientHeight = v; }
  get offsetHeight() {
    if (trackGridReads) gridOps.push('read:offsetHeight:' + this.className);
    if (this._offsetHeight > 0) return this._offsetHeight;
    if (this.classList.contains('s-ins')) return 72;
    if (this.classList.contains('s-sends')) return 96;
    if (this.classList.contains('s-foot')) return 114;
    return 0;
  }
  set offsetHeight(v) { this._offsetHeight = v; }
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
  addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); }
  removeEventListener(t, fn) { this.listeners[t] = (this.listeners[t] || []).filter((f) => f !== fn); }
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
}

const body = new El('body');
const viewMixer = new El('section');
viewMixer.id = 'viewMixer';
body.append(viewMixer);

const document = {
  body,
  activeElement: null,
  createElement: (t) => new El(t),
  createTextNode: (t) => String(t),
  addEventListener: () => {},
  removeEventListener: () => {},
  querySelector: (s) => body.querySelector(s),
  querySelectorAll: (s) => body.querySelectorAll(s),
};

const ctx = {
  window: null,
  document,
  location: { protocol: 'http:', port: '8000' },
  performance: { now: () => 1000 },
  addEventListener: () => {},
  removeEventListener: () => {},
  setTimeout,
  clearTimeout,
  innerWidth: 1200,
  console, JSON, Math, Number, String, Array, Object, Boolean, Promise, WeakMap, Map, Set, RegExp, parseFloat, parseInt, isFinite,
};
ctx.window = ctx;
vm.createContext(ctx);

function h(sel, attrs, ...kids) {
  const m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
  const el = document.createElement((m && m[1]) || 'div');
  if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => { if (t === '.') el.classList.add(n); else el.id = n; });
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'style' && typeof v === 'object') {
        for (const [sk, sv] of Object.entries(v)) {
          if (sv == null) continue;
          if (sk.startsWith('--')) el.style.setProperty(sk, sv);
          else el.style[sk] = sv;
        }
      } else if (k.startsWith('on') && typeof v === 'function') {
        el.addEventListener(k.slice(2), v);
      } else {
        el.setAttribute(k, v === true ? '' : v);
      }
    }
  }
  kids.flat().forEach((k) => el.append(k));
  return el;
}

const subs = {};
const HX = ctx.HX = {
  h,
  $: (s, r) => (r || body).querySelector(s),
  $$: (s, r) => (r || body).querySelectorAll(s),
  on: (ev, fn) => { (subs[ev] = subs[ev] || []).push(fn); },
  emit: (ev, d) => { (subs[ev] || []).slice().forEach((fn) => fn(d)); },
  onFrame: () => {},
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  log: () => {},
  toast: () => {},
  modalOpen: () => false,
  watchVisible: () => {},
  unwatchVisible: () => {},
  isVisible: () => true,
  bindDrag: () => {},
  dragY: () => {},
  markHeld: () => {},
  dbToPos: (d) => Math.max(0, Math.min(1, (d + 60) / 66)),
  posToDb: (p) => p * 66 - 60,
  fmtDb: (d) => String(d),
  fmtPan: (p) => String(p),
  dbToGain: () => 1,
  describeOp: (op) => ({ tool: op.param, args: op }),
  liveEngine: { PALETTE: ['#e05a54'], ref: () => null, send: () => undefined, touch: () => {}, afterChange: () => {} },
  mcp: { connected: false, tools: [], has: () => false, call: async () => ({}) },
};

function loadJs(rel) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
}
loadJs('js/store.js');
"""


class TestDawMixerPerf(unittest.TestCase):
    def test_devon_updates_inserts_in_place_without_render_wipe(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
function makeTrack(id, name, devs) {
  return {
    id, name, color: '#56a6cf', kind: 'audio', real: true,
    faderDb: 0, pan: 0, mute: false, solo: false, arm: false,
    sends: [], devices: devs || [], clips: [], meter: { l: -60, r: -60, pk: -60 },
  };
}
const t0 = makeTrack('t0', 'Drums', [
  { id: 'd0', name: 'Channel EQ', kind: 'plugin', on: true, params: [] },
  { id: 'd1', name: 'Glue Comp', kind: 'plugin', on: true, params: [] },
]);
const t1 = makeTrack('t1', 'Bass', [{ id: 'd2', name: 'Sub Bass', kind: 'plugin', on: true, params: [] }]);
const t2 = makeTrack('t2', 'Keys', [{ id: 'd3', name: 'Chorus', kind: 'plugin', on: true, params: [] }]);
const tHidden = makeTrack('t_hid', 'BGV Child', [{ id: 'd4', name: 'De-esser', kind: 'plugin', on: true, params: [] }]);
const r1 = makeTrack('r1', 'Verb', []); r1.isReturn = true;
const master = makeTrack('m1', 'Master', []); master.isMaster = true;

HX.groups = {
  list: [{ groupId: 1, name: 'VoxGrp', busId: 'r1', members: [{ trackId: 't_hid' }] }],
  ofBus: (t) => (t.id === 'r1' ? HX.groups.list[0] : null),
  ofMember: (t) => (t.id === 't_hid' ? HX.groups.list[0] : null),
  hidden: () => false,
  decorateStrip: () => {},
  withMembers: () => [],
};

HX.S.session = {
  name: 'PerfTest', tempo: 120, sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [t0, t1, t2, tHidden],
  returns: [r1],
  master,
};
HX.S.ui.view = 'mixer';

loadJs('js/mixer.js');
HX.mountMixer();

const initialRenderWrites = viewMixer._innerHtmlWrites;
const stripsBefore = viewMixer.querySelectorAll('.strip');
const t0StripBefore = stripsBefore[0];
const t1StripBefore = stripsBefore[1];
const t2StripBefore = stripsBefore[2];
const r1StripBefore = stripsBefore[3];
const m1StripBefore = stripsBefore[4];
const t0InsBoxBefore = t0StripBefore.querySelector('.s-ins');
const t1FirstInsBefore = t1StripBefore.querySelector('.ins');
const t0FirstOffBefore = t0InsBoxBefore.querySelectorAll('.ins')[0].classList.contains('off');

viewMixer._innerHtmlWrites = 0;

// 1. Bypass t0 device 0 via store + param event (matches live.js / HX.edit)
HX.setLocal({ trackId: 't0', param: 'devOn', key: 0 }, false);
HX.emit('param', { trackId: 't0', param: 'devOn', key: 0, after: false });

const stripsAfterOff = viewMixer.querySelectorAll('.strip');
const t0InsSlotsAfterOff = stripsAfterOff[0].querySelectorAll('.ins');
const offClassAfterBypass = t0InsSlotsAfterOff[0].classList.contains('off');
const secondOnAfterBypass = t0InsSlotsAfterOff[1].classList.contains('off');
const renderWritesAfterOff = viewMixer._innerHtmlWrites;
const sameStripEl = stripsAfterOff[0] === t0StripBefore;
const sameInsBox = stripsAfterOff[0].querySelector('.s-ins') === t0InsBoxBefore;
const sameSiblings = (
  stripsAfterOff[1] === t1StripBefore &&
  stripsAfterOff[2] === t2StripBefore &&
  stripsAfterOff[3] === r1StripBefore &&
  stripsAfterOff[4] === m1StripBefore &&
  stripsAfterOff[1].querySelector('.ins') === t1FirstInsBefore
);

// 2. Re-enable t0 device 0
t0.devices[0].on = true;
HX.emit('param', { trackId: 't0', param: 'devOn', key: 0, after: true });
const offClassAfterEnable = stripsAfterOff[0].querySelectorAll('.ins')[0].classList.contains('off');
const renderWritesAfterEnable = viewMixer._innerHtmlWrites;

// 3. devOn on a collapsed group member track (hidden in mixer) must not wipe visible strips
tHidden.devices[0].on = false;
HX.emit('param', { trackId: 't_hid', param: 'devOn', key: 0, after: false });
const renderWritesAfterHidden = viewMixer._innerHtmlWrites;
const sameStripAfterHidden = viewMixer.querySelectorAll('.strip')[0] === t0StripBefore;

console.log(JSON.stringify({
  initialRenderWrites,
  stripCount: stripsBefore.length,
  t0FirstOffBefore,
  offClassAfterBypass,
  secondOnAfterBypass,
  renderWritesAfterOff,
  sameStripEl,
  sameInsBox,
  sameSiblings,
  offClassAfterEnable,
  renderWritesAfterEnable,
  renderWritesAfterHidden,
  sameStripAfterHidden,
}));
"""
        r = _run_node(script)
        self.assertEqual(r["initialRenderWrites"], 1)
        self.assertEqual(r["stripCount"], 5)
        self.assertFalse(r["t0FirstOffBefore"])
        self.assertTrue(r["offClassAfterBypass"])
        self.assertFalse(r["secondOnAfterBypass"])
        self.assertEqual(r["renderWritesAfterOff"], 0)
        self.assertTrue(r["sameStripEl"])
        self.assertTrue(r["sameInsBox"])
        self.assertTrue(r["sameSiblings"])
        self.assertFalse(r["offClassAfterEnable"])
        self.assertEqual(r["renderWritesAfterEnable"], 0)
        self.assertEqual(r["renderWritesAfterHidden"], 0)
        self.assertTrue(r["sameStripAfterHidden"])

    def test_latency_badge_signature_cache_avoids_churn_on_select(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
function makeTrack(id, name) {
  return {
    id, name, color: '#56a6cf', kind: 'audio', real: true,
    faderDb: 0, pan: 0, mute: false, solo: false, arm: false,
    sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 },
  };
}
const t0 = makeTrack('t0', 'Drums');
const t1 = makeTrack('t1', 'Bass');
const master = makeTrack('m1', 'Master'); master.isMaster = true;

HX.S.session = {
  name: 'LatPerf', tempo: 120, sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [t0, t1],
  returns: [],
  master,
};

let currentBadge = null;
HX.lowLatency = {
  trackBadge: (t) => (t.id === 't0' ? currentBadge : null),
};
const slotsById = {};
HX.streamOut = {
  available: () => false,
  isStreamBus: () => true,
  mountStrip: (t, el, r) => {
    const slot = h('div.s-lat', { hidden: true, style: { display: 'none' } });
    r.latSlot = slot;
    slotsById[t.id] = slot;
    el.append(slot);
  },
};

loadJs('js/mixer.js');
HX.mountMixer();

// Reset counters after mountMixer's initial sync(t)
for (const s of Object.values(slotsById)) {
  s._innerHtmlWrites = 0;
  s._displayWrites = 0;
}

// 1. Repeated select emissions when badges are empty (null) must not touch DOM
for (let i = 0; i < 5; i++) HX.emit('select');
const emptySelectWrites = {
  t0Html: slotsById.t0._innerHtmlWrites,
  t0Disp: slotsById.t0._displayWrites,
  t1Html: slotsById.t1._innerHtmlWrites,
  t1Disp: slotsById.t1._displayWrites,
};

// 2. Appearing badge updates once, then stays cached across repeated selects
currentBadge = h('span.ll-track-lat.ll-ok', { title: 'Drums PDC latency: 12.4 ms' }, '12.4 ms');
HX.emit('select');
const afterFirstBadge = {
  t0Html: slotsById.t0._innerHtmlWrites,
  t0Disp: slotsById.t0._displayWrites,
  t0Hidden: slotsById.t0.hidden,
  t0Display: slotsById.t0.style.display,
  t0Text: slotsById.t0.textContent,
  t1Html: slotsById.t1._innerHtmlWrites,
};

for (let i = 0; i < 5; i++) {
  currentBadge = h('span.ll-track-lat.ll-ok', { title: 'Drums PDC latency: 12.4 ms' }, '12.4 ms');
  HX.emit('select');
}
const afterSameBadgeRepeats = {
  t0Html: slotsById.t0._innerHtmlWrites,
  t0Disp: slotsById.t0._displayWrites,
};

// 3. Changed badge updates once
currentBadge = h('span.ll-track-lat.ll-warn', { title: 'Drums PDC latency: 42.0 ms' }, '42.0 ms');
HX.emit('select');
const afterChangedBadge = {
  t0Html: slotsById.t0._innerHtmlWrites,
  t0Text: slotsById.t0.textContent,
};

// 4. Clearing badge updates once and stays cached afterwards
currentBadge = null;
HX.emit('select');
HX.emit('select');
HX.emit('select');
const afterCleared = {
  t0Html: slotsById.t0._innerHtmlWrites,
  t0Hidden: slotsById.t0.hidden,
  t0Display: slotsById.t0.style.display,
  t1Html: slotsById.t1._innerHtmlWrites,
};

console.log(JSON.stringify({
  emptySelectWrites,
  afterFirstBadge,
  afterSameBadgeRepeats,
  afterChangedBadge,
  afterCleared,
}));
"""
        r = _run_node(script)
        self.assertEqual(r["emptySelectWrites"], {"t0Html": 0, "t0Disp": 0, "t1Html": 0, "t1Disp": 0})
        self.assertEqual(r["afterFirstBadge"], {
            "t0Html": 1, "t0Disp": 1, "t0Hidden": False, "t0Display": "flex", "t0Text": "12.4 ms", "t1Html": 0,
        })
        self.assertEqual(r["afterSameBadgeRepeats"], {"t0Html": 1, "t0Disp": 1})
        self.assertEqual(r["afterChangedBadge"], {"t0Html": 2, "t0Text": "42.0 ms"})
        self.assertEqual(r["afterCleared"], {"t0Html": 3, "t0Hidden": True, "t0Display": "none", "t1Html": 0})

    def test_sync_strip_grid_batches_removals_reads_and_writes(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
HX.S.session = {
  name: 'GridPerf', tempo: 120, sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [
    { id: 't0', name: 'Drums', color: '#56a6cf', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
    { id: 't1', name: 'Bass', color: '#e05a54', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
  ],
  returns: [],
  master: { id: 'm1', name: 'Master', isMaster: true, color: '#888', faderDb: 0, pan: 0, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
};
HX.S.ui.view = 'mixer';

loadJs('js/mixer.js');
HX.mountMixer();

const mx = viewMixer.querySelector('.mx');
mx._scrollTopWrites = 0;

// Record ordered operations during a steady-state syncStripGrid() triggered by 'theme'
gridOps.length = 0;
trackGridReads = true;
HX.emit('theme');
trackGridReads = false;
const steadyOps = gridOps.slice();
const scrollWritesWhenZero = mx._scrollTopWrites;

// Verify scrollTop IS reset when non-zero
mx._scrollTop = 48;
mx._scrollTopWrites = 0;
HX.emit('theme');
const scrollWritesWhenPositive = mx._scrollTopWrites;
const scrollTopAfterReset = mx.scrollTop;

console.log(JSON.stringify({
  steadyOps,
  scrollWritesWhenZero,
  scrollWritesWhenPositive,
  scrollTopAfterReset,
}));
"""
        r = _run_node(script)
        ops = r["steadyOps"]
        removes = [i for i, op in enumerate(ops) if op.startswith("remove:")]
        reads = [i for i, op in enumerate(ops) if op.startswith("read:")]
        sets = [i for i, op in enumerate(ops) if op.startswith("set:")]

        self.assertTrue(removes, f"expected removeProperty batch, got {ops}")
        self.assertTrue(reads, f"expected layout reads, got {ops}")
        self.assertTrue(sets, f"expected setProperty writes, got {ops}")
        # All removals must precede every layout read; all layout reads must precede every setProperty write
        self.assertLess(max(removes), min(reads), ops)
        self.assertLess(max(reads), min(sets), ops)
        # --io-h had 0 elements (maxIo === 0) on mount, so it should neither be set nor removed on steady-state pass
        self.assertNotIn("remove:--io-h", ops)
        self.assertNotIn("set:--io-h=0px", ops)
        # No redundant scrollTop=0 write when already 0; resets when > 0
        self.assertEqual(r["scrollWritesWhenZero"], 0)
        self.assertEqual(r["scrollWritesWhenPositive"], 1)
        self.assertEqual(r["scrollTopAfterReset"], 0)

    VIEW_SWITCH = r"""
function mk(id, name) {
  return { id, name, color: '#56a6cf', kind: 'audio', faderDb: 0, pan: 0, mute: false, solo: false, arm: false,
    sends: [], devices: [{ id: 'd' + id, name: 'EQ', on: true }], clips: [], meter: { l: -60, r: -60, pk: -60 } };
}
const tracks = [];
for (let i = 0; i < 12; i++) tracks.push(mk('t' + i, 'Track ' + i));
HX.S.session = { name: 'Switch', tempo: 120, sampleRate: 48000, lengthBeats: 64, loop: { on: false, start: 0, end: 16 },
  tracks, returns: [], master: Object.assign(mk('m1', 'Master'), { isMaster: true }) };
HX.S.ui.view = 'mixer';
loadJs('js/mixer.js');
HX.mountMixer();
const stripsNow = () => viewMixer.querySelectorAll('.strip');
const show = (v) => { HX.S.ui.view = v; HX.emit('view', v); };
/* one trip to Arrange and back, recording what the Mixer measures and writes on the way in */
const trip = (whileHidden) => {
  show('arrange');
  if (whileHidden) whileHidden();
  gridOps.length = 0; trackGridReads = true;
  show('mixer');
  trackGridReads = false;
  return gridOps.slice();
};
"""

    def test_mixer_view_switch_reuses_strips_and_skips_unchanged_grid(self):
        """80-track Mixer switch: 240 ms Chromium / 850-990 ms WebKit, mostly two forced full re-measures of an unchanged
        strip grid on every reveal. Reveals with nothing changed must reuse the strips and measure nothing."""
        r = _run_node((HARNESS % json.dumps(str(ROOT))) + self.VIEW_SWITCH + r"""
const before = stripsNow();
const out = {};
out.clean1 = trip();
out.clean2 = trip();
const after = stripsNow();
out.sameStrips = before.length === after.length && before.every((s, i) => s === after[i]);
out.count = after.length;
out.fader = trip(() => { tracks[0].faderDb = -6; HX.emit('param', { trackId: 't0', param: 'fader' }); });
out.solo = trip(() => { tracks[1].solo = true; HX.emit('param', { trackId: 't1', param: 'solo' }); });
out.rename = trip(() => { tracks[2].name = 'A much longer track name'; HX.emit('param', { trackId: 't2', param: 'name' }); });
out.afterRename = trip();
out.resize = trip(() => { ctx.innerWidth = 900; });
out.afterResize = trip();
out.devOn = trip(() => { tracks[3].devices[0].on = false; HX.emit('param', { trackId: 't3', param: 'devOn' }); });
out.stripsKept = stripsNow().every((s, i) => s === after[i]);
console.log(JSON.stringify(out));
""")
        self.assertTrue(r["sameStrips"], "switching to the Mixer rebuilt the strips")
        self.assertTrue(r["stripsKept"], "a param change while hidden rebuilt the strips")
        self.assertEqual(r["count"], 13)
        for key in ("clean1", "clean2", "fader", "solo", "afterRename", "afterResize"):
            self.assertEqual(r[key], [], f"{key}: an unchanged strip grid was re-measured on reveal: {r[key]}")
        for key in ("rename", "resize", "devOn"):
            self.assertIn("read:mh", r[key], f"{key}: a change made while hidden was not re-measured on reveal")

    def test_clear_solo_buttons_walk_once_and_write_only_on_change(self):
        r = _run_node((HARNESS % json.dumps(str(ROOT))) + self.VIEW_SWITCH + r"""
const btn = viewMixer.querySelector('#mxClearSolo');
let writes = 0, walks = 0;
const sa = btn.setAttribute.bind(btn);
btn.setAttribute = (k, v) => { if (k === 'aria-pressed') writes++; return sa(k, v); };
const all = HX.allTracks;
HX.allTracks = () => { walks++; return all(); };
const solo = (i, v) => { tracks[i].solo = v; HX.syncMuteSoloButtons(); };
const out = {};
walks = 0; solo(0, true); out.walksPerSync = walks;
writes = 0;
solo(1, true); solo(2, true); solo(2, false); solo(1, false);
out.sameState = writes;
solo(0, false); out.toOff = writes; out.offPressed = btn.getAttribute('aria-pressed'); out.disabled = btn.disabled;
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["walksPerSync"], 1, "Clear Solo / Unmute All walked the track list more than once")
        self.assertEqual(r["sameState"], 0, "Clear Solo was rewritten although any-solo stayed on")
        self.assertEqual(r["toOff"], 1)
        self.assertEqual(r["offPressed"], "false")
        self.assertTrue(r["disabled"])

    def test_new_tracks_from_the_mixer_start_disarmed(self):
        src = (ROOT / "js" / "mixer.js").read_text(encoding="utf-8")
        frozen = src[src.index("const frozenTrack = {"):]
        self.assertIn("arm: false", frozen[:frozen.index("clips: [")])
        ret = src[src.index("isReturn: true,\n                faderDb: -3.0"):]
        self.assertIn("arm: false", ret[:ret.index("devices:")])


if __name__ == "__main__":
    unittest.main()
