"""Unit tests for Ableton Live 12 transport & mixer extras:
- Punch-In (#btnPunchIn) & Punch-Out (#btnPunchOut) toggles (live engine + Demo mock)
- Count-In (#countInSel: None, 1 Bar, 2 Bars, 4 Bars) persisted in localStorage hx_count_in
- Mixer Track Delay (D toggle #btnTrackDelay, -500..+500 ms via HX.edit)
- Scene Tempo & Time Signature header parsing/editing & launch update (clips.js)
- Assign Track Color to Clips in track colour popover (mixer.js, one undo step)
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


MINI_DOM = r"""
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
    this.style = { setProperty: () => {} };
    this.classList = new ClassList();
    this.listeners = {};
    this._text = '';
    this.hidden = false;
    this.disabled = false;
    this.value = '';
    this.scrollLeft = 0;
    this.clientWidth = 80;
    this.clientHeight = 120;
  }
  set id(v) { this._id = v; this.attributes.id = v; }
  get id() { return this._id || ''; }
  set className(v) { this.classList = new ClassList(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => this.classList.add(c)); }
  get className() { return [...this.classList._s].join(' '); }
  set textContent(v) { this._text = String(v == null ? '' : v); this.children = []; }
  get textContent() { return this._text + this.children.map((c) => typeof c === 'string' ? c : c.textContent).join(''); }
  set innerHTML(v) { this._text = String(v || ''); this.children = []; }
  append(...nodes) {
    for (const n of nodes) {
      if (n == null || n === false) continue;
      if (typeof n === 'string') this._text += n;
      else { n.parentNode = this; this.children.push(n); }
    }
  }
  remove() { if (this.parentNode) { const i = this.parentNode.children.indexOf(this); if (i >= 0) this.parentNode.children.splice(i, 1); this.parentNode = null; } }
  setAttribute(k, v) { this.attributes[k] = String(v); if (k === 'id') this._id = String(v); }
  getAttribute(k) { return this.attributes[k] !== undefined ? this.attributes[k] : null; }
  addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); }
  dispatchEvent(ev) {
    ev.target = ev.target || this;
    ev.stopPropagation = ev.stopPropagation || (() => {});
    ev.preventDefault = ev.preventDefault || (() => {});
    (this.listeners[ev.type] || []).forEach((fn) => fn(ev));
  }
  click() { this.dispatchEvent({ type: 'click' }); }
  focus() {}
  select() {}
  contains(n) { let x = n; while (x) { if (x === this) return true; x = x.parentNode; } return false; }
  getBoundingClientRect() { return { left: 10, top: 10, right: 90, bottom: 40, width: 80, height: 30 }; }
  closest() { return null; }
  querySelectorAll(sel) {
    const out = [];
    const match = (el) => {
      if (sel.startsWith('#')) return el.id === sel.slice(1);
      if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
      return el.tagName.toLowerCase() === sel.toLowerCase();
    };
    const walk = (el) => {
      for (const c of el.children) {
        if (typeof c === 'object') { if (match(c)) out.push(c); walk(c); }
      }
    };
    walk(this);
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

const storage = new Map();
const localStorage = {
  getItem: (k) => (storage.has(k) ? storage.get(k) : null),
  setItem: (k, v) => storage.set(k, String(v)),
  removeItem: (k) => storage.delete(k),
};
const body = new El('body');
const document = {
  body,
  activeElement: null,
  documentElement: { dataset: {} },
  createElement: (t) => new El(t),
  addEventListener: () => {},
  querySelector: (s) => body.querySelector(s),
  querySelectorAll: (s) => body.querySelectorAll(s),
};
const ctx = {
  window: null, document, localStorage,
  performance: { now: () => 1000 },
  requestAnimationFrame: () => 0,
  addEventListener: () => {}, removeEventListener: () => {},
  setTimeout, clearTimeout, innerWidth: 1200,
  console, JSON, Math, Number, String, Array, Object, Boolean, Promise, WeakMap, Map, Set, RegExp, parseFloat, parseInt, isFinite,
};
ctx.window = ctx;
vm.createContext(ctx);

function h(sel, attrs, ...kids) {
  const parts = sel.split(/(?=[.#])/);
  const el = new El(parts[0] || 'div');
  for (const p of parts.slice(1)) {
    if (p[0] === '#') el.id = p.slice(1);
    else if (p[0] === '.') el.classList.add(p.slice(1));
  }
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null || v === false) continue;
      if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
      else if (k === 'class') String(v).split(/\s+/).filter(Boolean).forEach((c) => el.classList.add(c));
      else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else if (k === 'value') el.value = String(v);
      else el.setAttribute(k, v);
    }
  }
  kids.flat().forEach((k) => el.append(k));
  return el;
}

const evs = {};
const logs = [];
const mcpCalls = [];
const HX = ctx.HX = {
  h,
  $: (s, r) => (r || body).querySelector(s),
  $$: (s, r) => (r || body).querySelectorAll(s),
  on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
  emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  log: (k, m) => logs.push([k, m]),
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
  selectPress: () => {},
  selectClick: () => {},
  select: () => {},
  isTrackSelected: () => false,
  describeOp: (op) => ({ tool: op.param, args: op }),
  liveEngine: {
    PALETTE: ['#e06c75', '#61afef', '#98c379'],
    ref: () => null,
    send: () => undefined,
    touch: () => {},
    afterChange: () => {},
  },
  mcp: {
    connected: false,
    tools: [],
    call: async (name, args) => { mcpCalls.push([name, args]); return args; },
    play: async () => {},
    stop: async () => {},
    locate: async () => {},
  },
};

function loadJs(rel) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
}
"""


class TestDawTransportMixerExtras(unittest.TestCase):
    def test_html_has_punch_and_countin_controls(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="btnPunchIn"', html)
        self.assertIn('id="btnPunchOut"', html)
        self.assertIn('id="topCountIn"', html)
        self.assertIn(">None</option>", html)
        self.assertIn(">1 Bar</option>", html)
        self.assertIn(">2 Bars</option>", html)
        self.assertIn(">4 Bars</option>", html)

    def test_punch_in_out_demo_and_live_engine(self):
        script = (MINI_DOM % json.dumps(str(ROOT))) + r"""
loadJs('js/store.js');
HX.log = (k, m) => logs.push([k, m]);
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 }, tracks: [], returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
};
loadJs('js/transport.js');

(async () => {
  await HX.togglePunchIn();
  const demoIn = HX.T.punchIn;
  const demoLogs = logs.filter((x) => x[0] === 'mock' && x[1].startsWith('transport_set_punch'));

  HX.mcp.connected = true;
  HX.mcp.tools = ['transport_set_punch'];
  await HX.togglePunchOut();
  const liveState = { punchIn: HX.T.punchIn, punchOut: HX.T.punchOut };
  console.log(JSON.stringify({ demoIn, demoLogs, liveState, mcpCalls }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["demoIn"])
        self.assertEqual(len(r["demoLogs"]), 1)
        self.assertIn('"punch_in":true', r["demoLogs"][0][1])
        self.assertEqual(r["liveState"], {"punchIn": True, "punchOut": True})
        self.assertEqual(
            r["mcpCalls"],
            [["transport_set_punch", {"punch_in": True, "punch_out": True}]],
        )

    def test_count_in_persisted_in_localstorage(self):
        script = (MINI_DOM % json.dumps(str(ROOT))) + r"""
loadJs('js/store.js');
HX.T = { metro: false, countInBars: 0 };
const sel = h('select#countInSel');
body.append(sel);
loadJs('js/batchd.js');
HX.batchd.mountTransport();

(async () => {
  await HX.batchd.setCountIn(2);
  const stored = localStorage.getItem('hx_count_in');
  HX.T.countInBars = 0;
  HX.batchd.mountTransport();
  console.log(JSON.stringify({ stored, restored: HX.T.countInBars, selVal: sel.value }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["stored"], "2")
        self.assertEqual(r["restored"], 2)
        self.assertEqual(r["selVal"], "2")

    def test_mixer_track_delay_toggle_and_edit_undo(self):
        script = (MINI_DOM % json.dumps(str(ROOT))) + r"""
loadJs('js/store.js');
HX.T = { playing: false };
HX.onFrame = () => {};
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [
    { id: 't1', name: 'Drums', color: '#e06c75', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, delayMs: 0, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
  ],
  returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, color: '#888', faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
};
const viewMixer = h('div#viewMixer');
body.append(viewMixer);
loadJs('js/mixer.js');
HX.mountMixer();

(async () => {
  const btn = HX.$('#btnTrackDelay');
  const delayRow = viewMixer.querySelector('.s-delay');
  const inp = viewMixer.querySelector('.delay-inp');
  const hiddenBefore = delayRow.hidden;
  btn.click();
  const hiddenAfter = delayRow.hidden;

  inp.value = '650';
  inp.dispatchEvent({ type: 'change' });
  await Promise.resolve();
  const clamped = HX.S.session.tracks[0].delayMs;

  await HX.undo();
  const afterUndo = HX.S.session.tracks[0].delayMs;
  console.log(JSON.stringify({ hasBtn: !!btn, hiddenBefore, hiddenAfter, clamped, afterUndo }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["hasBtn"])
        self.assertTrue(r["hiddenBefore"])
        self.assertFalse(r["hiddenAfter"])
        self.assertEqual(r["clamped"], 500)
        self.assertEqual(r["afterUndo"], 0)

    def test_assign_track_color_to_clips_single_undo_step(self):
        script = (MINI_DOM % json.dumps(str(ROOT))) + r"""
loadJs('js/store.js');
HX.T = { playing: false };
HX.onFrame = () => {};
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [
    {
      id: 't1', name: 'Keys', color: '#61afef', faderDb: 0, pan: 0, mute: false, solo: false, arm: false,
      sends: [], devices: [], meter: { l: -60, r: -60, pk: -60 },
      clips: [
        { id: 'c1', name: 'Intro', start: 0, len: 4, color: '#e06c75' },
        { id: 'c2', name: 'Verse', start: 4, len: 4, color: null },
      ],
    },
  ],
  returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, color: '#888', faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
};
const viewMixer = h('div#viewMixer');
body.append(viewMixer);
loadJs('js/mixer.js');
HX.mountMixer();

(async () => {
  const chip = viewMixer.querySelector('.chip');
  chip.click();
  const actionBtn = body.querySelector('.swatch-action');
  actionBtn.click();
  await Promise.resolve();
  const colorsAfter = HX.S.session.tracks[0].clips.map((c) => c.color);
  const histLen = HX.S.history.length;
  await HX.undo();
  const colorsUndo = HX.S.session.tracks[0].clips.map((c) => c.color);
  console.log(JSON.stringify({ hasAction: !!actionBtn, colorsAfter, histLen, colorsUndo }));
})();
"""
        r = _run_node(script)
        self.assertTrue(r["hasAction"])
        self.assertEqual(r["colorsAfter"], ["#61afef", "#61afef"])
        self.assertEqual(r["histLen"], 1)
        self.assertEqual(r["colorsUndo"], ["#e06c75", None])

    def test_scene_tempo_meter_parse_edit_and_launch(self):
        script = (MINI_DOM % json.dumps(str(ROOT))) + r"""
loadJs('js/store.js');
HX.S.session = {
  name: 'Demo', tempo: 92, sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [
    { id: 't1', name: 'Drums', color: '#e06c75', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
  ],
  returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, color: '#888', faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -60, r: -60, pk: -60 } },
};
HX.S.scenes = [
  { name: 'Intro', len: 16, slots: [{ name: 'Drums 1', clipId: 'c1', len: 16 }] },
];
const viewSession = h('div#viewSession');
body.append(viewSession);
loadJs('js/transport.js');
const tempoCalls = [], meterCalls = [];
HX.tempo = {
  setBpm: (v) => { tempoCalls.push(v); HX.S.session.tempo = v; },
  setMeter: (v) => { meterCalls.push(v); },
};
loadJs('js/clips.js');
HX.mountSession();

const parsed1 = HX.parseSceneHeader('Chorus 128 BPM 4/4');
const parsed2 = HX.parseSceneHeader('Bridge 95.5bpm 6/8');
HX.renameScene(0, 'Chorus 128 BPM 3/4');
HX.launchScene(0);
console.log(JSON.stringify({
  parsed1, parsed2,
  renamed: HX.S.scenes[0].name,
  tempoCalls, meterCalls,
}));
"""
        r = _run_node(script)
        self.assertEqual(r["parsed1"], {"bpm": 128, "meter": "4/4", "num": 4, "den": 4})
        self.assertEqual(r["parsed2"], {"bpm": 95.5, "meter": "6/8", "num": 6, "den": 8})
        self.assertEqual(r["renamed"], "Chorus 128 BPM 3/4")
        self.assertEqual(r["tempoCalls"], [128])
        self.assertEqual(r["meterCalls"], ["3/4"])


if __name__ == "__main__":
    unittest.main()
