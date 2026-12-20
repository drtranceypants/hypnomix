"""Tests for Stock Device Visualizers & Interactive Editors (window.HX.stockVis)."""
import json
import re
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"
DAW_CSS = ROOT / "hypnomix" / "app" / "daw" / "css"
JS_PATH = DAW_JS / "stock_visualizers.js"
CSS_PATH = DAW_CSS / "stock_visualizers.css"


def _run_node(body: str):
    """Run a Node script with stock_visualizers.js loaded into a lightweight DOM sandbox."""
    harness = f"""
const fs = require('fs');
const vm = require('vm');

function makeClassList(el) {{
  const set = new Set();
  return {{
    add(...cs) {{ cs.forEach((c) => c && set.add(c)); }},
    remove(...cs) {{ cs.forEach((c) => set.delete(c)); }},
    toggle(c, force) {{
      const on = force !== undefined ? !!force : !set.has(c);
      if (on) set.add(c); else set.delete(c);
      return on;
    }},
    contains(c) {{ return set.has(c); }},
    toArray() {{ return Array.from(set); }},
  }};
}}

function makeCanvasCtx() {{
  const ops = [];
  const noop = () => {{}};
  return new Proxy({{
    ops,
    setTransform: noop, clearRect: noop, beginPath: noop, closePath: noop,
    moveTo: noop, lineTo: noop, stroke: () => ops.push('stroke'), fill: () => ops.push('fill'),
    arc: () => ops.push('arc'), fillRect: () => ops.push('fillRect'),
    strokeRect: noop, fillText: () => ops.push('fillText'),
    save: noop, restore: noop, setLineDash: noop,
  }}, {{
    get(t, k) {{ return k in t ? t[k] : noop; }},
    set(t, k, v) {{ t[k] = v; return true; }},
  }});
}}

function makeEl(tag) {{
  const attrs = Object.create(null);
  const listeners = Object.create(null);
  const styleMap = Object.create(null);
  const el = {{
    nodeType: 1,
    tagName: String(tag || 'DIV').toUpperCase(),
    children: [],
    childNodes: [],
    parentNode: null,
    textContent: '',
    hidden: false,
    width: 240,
    height: 110,
    clientWidth: 240,
    clientHeight: 110,
    classList: makeClassList(),
    style: new Proxy(styleMap, {{
      get(t, k) {{
        if (k === 'setProperty') return (pk, pv) => {{ t[pk] = String(pv); }};
        return t[k] || '';
      }},
      set(t, k, v) {{ t[k] = String(v); return true; }},
    }}),
    get isConnected() {{
      let p = el;
      while (p) {{
        if (p === doc.body || p === doc.documentElement) return true;
        p = p.parentNode;
      }}
      return false;
    }},
    get firstChild() {{ return el.children[0] || null; }},
    append(...kids) {{
      kids.flat().forEach((k) => {{
        if (k == null || k === false) return;
        const node = typeof k === 'object' && k.nodeType ? k : {{ nodeType: 3, textContent: String(k), parentNode: null }};
        node.parentNode = el;
        el.children.push(node);
        el.childNodes.push(node);
      }});
    }},
    removeChild(child) {{
      const i = el.children.indexOf(child);
      if (i >= 0) {{ el.children.splice(i, 1); el.childNodes.splice(i, 1); child.parentNode = null; }}
      return child;
    }},
    remove() {{ if (el.parentNode) el.parentNode.removeChild(el); }},
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    getAttribute(k) {{ return k in attrs ? attrs[k] : null; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{
      if (!listeners[ev]) return;
      listeners[ev] = listeners[ev].filter((f) => f !== fn);
    }},
    dispatchEvent(ev) {{
      const list = (listeners[ev.type] || []).slice();
      list.forEach((fn) => fn(ev));
    }},
    click() {{ el.dispatchEvent({{ type: 'click', button: 0, preventDefault() {{}}, stopPropagation() {{}} }}); }},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: el.clientWidth, height: el.clientHeight }}; }},
    setPointerCapture() {{}},
    getContext() {{ return (el._ctx = el._ctx || makeCanvasCtx()); }},
    querySelector(sel) {{
      const all = el.querySelectorAll(sel);
      return all[0] || null;
    }},
    querySelectorAll(sel) {{
      const out = [];
      const walk = (n) => {{
        for (const c of (n.children || [])) {{
          if (c.nodeType === 1) {{
            if (matches(c, sel)) out.push(c);
            walk(c);
          }}
        }}
      }};
      walk(el);
      return out;
    }},
    closest() {{ return null; }},
  }};
  return el;
}}

function matches(el, sel) {{
  if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
  return el.tagName.toLowerCase() === sel.toLowerCase();
}}

const docListeners = Object.create(null);
const doc = {{
  hidden: false,
  documentElement: {{
    nodeType: 1,
    getAttribute: () => 'dark',
    children: [],
  }},
  body: null,
  createElement: (tag) => makeEl(tag),
  createTextNode: (t) => ({{ nodeType: 3, textContent: String(t), parentNode: null }}),
  addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
  removeEventListener: (ev, fn) => {{ if (docListeners[ev]) docListeners[ev] = docListeners[ev].filter((f) => f !== fn); }},
  dispatchKey: (key) => {{ (docListeners.keydown || []).slice().forEach((fn) => fn({{ key }})); }},
}};
doc.body = makeEl('body');
doc.body.parentNode = doc.documentElement;

let rafSeq = 0;
const rafQueue = new Map();
const liveCalls = [];
const commitCalls = [];
const editCalls = [];
const emitCalls = [];
const resizeObservers = [];

class MockResizeObserver {{
  constructor(cb) {{
    this.cb = cb;
    this.targets = new Set();
    this.disconnected = false;
    resizeObservers.push(this);
  }}
  observe(t) {{ this.targets.add(t); }}
  unobserve(t) {{ this.targets.delete(t); }}
  disconnect() {{ this.targets.clear(); this.disconnected = true; }}
  trigger() {{ if (!this.disconnected) this.cb([]); }}
}}

const ctx = {{
  window: null,
  document: doc,
  performance: {{ now: () => 1000 }},
  devicePixelRatio: 1,
  ResizeObserver: MockResizeObserver,
  requestAnimationFrame: (fn) => {{ const id = ++rafSeq; rafQueue.set(id, fn); return id; }},
  cancelAnimationFrame: (id) => {{ rafQueue.delete(id); }},
  getComputedStyle: () => ({{ getPropertyValue: () => '' }}),
  Float32Array, Math, Object, Array, JSON, Number, String, Set, Map, RegExp, Date, Error,
  HX: {{
    S: {{ transport: {{ playing: true }} }},
    live: (op, v) => liveCalls.push({{ op, v }}),
    commit: (label, ops) => commitCalls.push({{ label, ops }}),
    edit: (op, after, label) => editCalls.push({{ op, after, label }}),
    emit: (ev, data) => emitCalls.push({{ ev, data }}),
    on: () => () => {{}},
  }},
  _liveCalls: liveCalls,
  _commitCalls: commitCalls,
  _editCalls: editCalls,
  _emitCalls: emitCalls,
  _resizeObservers: resizeObservers,
  _rafQueue: rafQueue,
}};
ctx.window = ctx;

vm.runInNewContext(fs.readFileSync({json.dumps(str(JS_PATH))}, 'utf8'), ctx);
const res = vm.runInNewContext(`(() => {{
{body}
}})()`, ctx);
console.log(JSON.stringify(res));
"""
    proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
    if proc.returncode != 0:
        raise AssertionError(f"Node execution failed:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}")
    return json.loads(proc.stdout.strip())


class StockVisualizersTest(unittest.TestCase):
    def test_js_syntax(self):
        r = subprocess.run(["node", "--check", str(JS_PATH)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(r.returncode, 0, f"Syntax error in stock_visualizers.js: {r.stderr}")

    def test_brand_name_hygiene_and_safe_html(self):
        from tests.test_repo_rules import names_in
        from tests.test_dawfix_frontend import Escaping

        js_text = JS_PATH.read_text(encoding="utf-8")
        css_text = CSS_PATH.read_text(encoding="utf-8")
        self.assertEqual(names_in(js_text), set(), "stock_visualizers.js contains a disallowed commercial brand name")
        self.assertEqual(names_in(css_text), set(), "stock_visualizers.css contains a disallowed commercial brand name")
        self.assertEqual(Escaping().bad_in(JS_PATH.name, js_text), [], "stock_visualizers.js has an unescaped HTML sink")
        self.assertIsNone(re.search(r"""setAttribute\(\s*['"]on""", js_text), "inline event handler attribute found")

    def test_classify_all_nine_families_and_unknown(self):
        out = _run_node("""
const C = HX.stockVis.classify;
return {
  eq1: C({ name: 'ACE EQ', kind: 'eq' }),
  eq2: C({ name: 'Parametric EQ', kind: 'plugin' }),
  eq3: C({ name: 'High/Low Pass', kind: 'plugin' }),
  eq4: C({ name: 'Studio EQ', kind: 'plugin' }),
  comp1: C({ name: 'ACE Compressor', kind: 'comp' }),
  comp2: C({ name: 'ACE Expander', kind: 'plugin' }),
  comp3: C({ name: 'Hypnomix Limiter', kind: 'limiter' }),
  comp4: C({ name: 'Glue Dynamics', kind: 'plugin' }),
  flt1: C({ name: 'Auto Filter', kind: 'plugin' }),
  flt2: C({ name: 'DJ Filter', kind: 'plugin' }),
  rev1: C({ name: 'ACE Reverb', kind: 'reverb' }),
  rev2: C({ name: 'Concert Hall', kind: 'plugin' }),
  rev3: C({ name: 'Vintage Plate', kind: 'plugin' }),
  dly1: C({ name: 'ACE Delay', kind: 'delay' }),
  dly2: C({ name: 'Ping-Pong Echo', kind: 'plugin' }),
  sat1: C({ name: 'Saturator', kind: 'sat' }),
  sat2: C({ name: 'Tape Overdrive', kind: 'plugin' }),
  sat3: C({ name: 'Warm Distortion', kind: 'plugin' }),
  mod1: C({ name: 'Stereo Chorus', kind: 'plugin' }),
  mod2: C({ name: 'Dual Phaser', kind: 'plugin' }),
  mod3: C({ name: 'Classic Flanger', kind: 'plugin' }),
  mod4: C({ name: 'Opto Tremolo', kind: 'plugin' }),
  mod5: C({ name: 'Pitch Vibrato', kind: 'plugin' }),
  util1: C({ name: 'Utility', kind: 'plugin' }),
  util2: C({ name: 'Gain Trim', kind: 'plugin' }),
  util3: C({ name: 'Stereo Scope', kind: 'plugin' }),
  ent1: C({ name: 'The Entrancer', kind: 'hx' }),
  ent2: C({ name: 'HypnoMix Entrancer', kind: 'plugin' }),
  ent3: C({ name: 'Entrancer FX', kind: 'plugin' }),
  turn1: C({ name: 'HypnoMix Turnaround', kind: 'hx' }),
  unk1: C({ name: 'De-esser', kind: 'deess' }),
  unk2: C({ name: 'Electric Piano', kind: 'instrument', params: [{ n: 'Drive', v: 10 }, { n: 'Tremolo', v: 20 }] }),
  unk3: C({ name: 'Mystery Box', kind: 'plugin', params: [{ n: 'Mix', v: 50 }] }),
  unk4: C(null),
};
""")
        self.assertEqual(out["eq1"], "eq")
        self.assertEqual(out["eq2"], "eq")
        self.assertEqual(out["eq3"], "eq")
        self.assertEqual(out["eq4"], "eq")
        self.assertEqual(out["comp1"], "comp")
        self.assertEqual(out["comp2"], "comp")
        self.assertEqual(out["comp3"], "comp")
        self.assertEqual(out["comp4"], "comp")
        self.assertEqual(out["flt1"], "filter")
        self.assertEqual(out["flt2"], "filter")
        self.assertEqual(out["rev1"], "reverb")
        self.assertEqual(out["rev2"], "reverb")
        self.assertEqual(out["rev3"], "reverb")
        self.assertEqual(out["dly1"], "delay")
        self.assertEqual(out["dly2"], "delay")
        self.assertEqual(out["sat1"], "saturator")
        self.assertEqual(out["sat2"], "saturator")
        self.assertEqual(out["sat3"], "saturator")
        for k in ("mod1", "mod2", "mod3", "mod4", "mod5"):
            self.assertEqual(out[k], "mod", k)
        for k in ("util1", "util2", "util3"):
            self.assertEqual(out[k], "utility", k)
        for k in ("ent1", "ent2", "ent3"):
            self.assertEqual(out[k], "entrancer", k)
        self.assertEqual(out["turn1"], "turnaround")       # Turnaround has its own fill timeline, not the Entrancer's panel
        for k in ("unk1", "unk2", "unk3", "unk4"):
            self.assertIsNone(out[k], k)

    def test_biquad_eq_magnitude_math(self):
        out = _run_node("""
const B = HX.stockVis.biquadDb;
const S = HX.stockVis.sumEqDb;
const bands = [
  { type: 'bell', freq: 1000, gain: 6, q: 1.4, enabled: true },
  { type: 'lowshelf', freq: 150, gain: -6, q: 0.707, enabled: true },
];
return {
  bellCenter: B(1000, 'bell', 1000, 6, 1.4),
  bellFar: B(50, 'bell', 1000, 6, 1.4),
  bellFlat: B(1000, 'bell', 1000, 0, 1.4),
  loShelfLow: B(30, 'lowshelf', 200, 6, 0.707),
  loShelfHigh: B(10000, 'lowshelf', 200, 6, 0.707),
  hiShelfLow: B(40, 'highshelf', 4000, 6, 0.707),
  hiShelfHigh: B(16000, 'highshelf', 4000, 6, 0.707),
  loCutCutoff: B(200, 'lowcut', 200, 0, 0.70710678),
  loCutBelow: B(50, 'lowcut', 200, 0, 0.70710678),
  loCutPass: B(4000, 'lowcut', 200, 0, 0.70710678),
  hiCutCutoff: B(2000, 'highcut', 2000, 0, 0.70710678),
  hiCutAbove: B(8000, 'highcut', 2000, 0, 0.70710678),
  hiCutPass: B(100, 'highcut', 2000, 0, 0.70710678),
  notchCenter: B(1000, 'notch', 1000, 0, 4.0),
  notchFar: B(100, 'notch', 1000, 0, 4.0),
  sum1kFull: S(1000, bands, 0, 100),
  sum1kHalf: S(1000, bands, 0, 50),
};
""")
        # Bell: +6 dB at center, ~0 dB far away, 0 when flat
        self.assertAlmostEqual(out["bellCenter"], 6.0, delta=0.15)
        self.assertAlmostEqual(out["bellFar"], 0.0, delta=0.25)
        self.assertEqual(out["bellFlat"], 0.0)
        # Low shelf: ~+6 dB at 30 Hz, ~0 dB at 10 kHz
        self.assertAlmostEqual(out["loShelfLow"], 6.0, delta=0.35)
        self.assertAlmostEqual(out["loShelfHigh"], 0.0, delta=0.15)
        # High shelf: ~0 dB at 40 Hz, ~+6 dB near 16 kHz
        self.assertAlmostEqual(out["hiShelfLow"], 0.0, delta=0.15)
        self.assertGreater(out["hiShelfHigh"], 4.8)
        # Low cut (HPF): -3 dB at cutoff, < -20 dB two octaves below, ~0 dB in passband
        self.assertAlmostEqual(out["loCutCutoff"], -3.01, delta=0.2)
        self.assertLess(out["loCutBelow"], -20.0)
        self.assertAlmostEqual(out["loCutPass"], 0.0, delta=0.1)
        # High cut (LPF): -3 dB at cutoff, < -20 dB two octaves above, ~0 dB in passband
        self.assertAlmostEqual(out["hiCutCutoff"], -3.01, delta=0.2)
        self.assertLess(out["hiCutAbove"], -20.0)
        self.assertAlmostEqual(out["hiCutPass"], 0.0, delta=0.1)
        # Notch: deep cut at center, ~0 dB away
        self.assertLess(out["notchCenter"], -35.0)
        self.assertAlmostEqual(out["notchFar"], 0.0, delta=0.15)
        # Sum scaling
        self.assertAlmostEqual(out["sum1kFull"], 6.0, delta=0.3)
        self.assertAlmostEqual(out["sum1kHalf"], 3.0, delta=0.3)

    def test_compressor_transfer_and_gr_math(self):
        out = _run_node("""
const T = HX.stockVis.compTransferDb;
const GR = HX.stockVis.compGainReductionDb;
const hardComp = { threshold: -20, ratio: 4, knee: 0, makeup: 0 };
const softComp = { threshold: -20, ratio: 4, knee: 8, makeup: 0 };
const lim = { threshold: -6, ceiling: -1, isLimiter: true, knee: 0 };
return {
  belowOut: T(-30, hardComp),
  belowGr: GR(-30, hardComp),
  aboveOut: T(-8, hardComp),
  aboveGr: GR(-8, hardComp),
  kneeAtThrOut: T(-20, softComp),
  kneeAtThrGr: GR(-20, softComp),
  kneeHardAtThrGr: GR(-20, hardComp),
  limHighInOut: T(0, lim),
  limHighInGr: GR(0, lim),
  withMakeup: T(-8, Object.assign({}, hardComp, { makeup: 5 })),
};
""")
        # Below threshold: 1:1 unity, 0 dB GR
        self.assertAlmostEqual(out["belowOut"], -30.0, places=4)
        self.assertAlmostEqual(out["belowGr"], 0.0, places=4)
        # Above threshold (-8 is 12 dB over -20 at 4:1 -> output -17 dB, GR = 9 dB)
        self.assertAlmostEqual(out["aboveOut"], -17.0, places=4)
        self.assertAlmostEqual(out["aboveGr"], 9.0, places=4)
        # Soft knee introduces smooth attenuation right at threshold (where hard knee has 0)
        self.assertEqual(out["kneeHardAtThrGr"], 0.0)
        self.assertGreater(out["kneeAtThrGr"], 0.5)
        self.assertLess(out["kneeAtThrOut"], -20.0)
        # Limiter clamps output below ceiling & applies strong GR
        self.assertLessEqual(out["limHighInOut"], -1.0)
        self.assertGreater(out["limHighInGr"], 5.5)
        # Makeup adds linearly
        self.assertAlmostEqual(out["withMakeup"], -12.0, places=4)

    def test_waveshaper_curve_math(self):
        out = _run_node("""
const W = HX.stockVis.waveshape;
return {
  analog0: W(0, 'analog', 12, 0, 1),
  analogPos: W(0.5, 'analog', 12, 0, 1),
  analogNeg: W(-0.5, 'analog', 12, 0, 1),
  softPeak: W(1.0, 'soft', 12, 0, 1),
  mediumMid: W(0.5, 'medium', 12, 0, 1),
  hardClip: W(0.9, 'hard', 18, 0, 1),
  sinoidFold: W(0.9, 'sinoid', 12, 0, 1),
  dryMix: W(0.4, 'hard', 24, 0, 0),
};
""")
        self.assertAlmostEqual(out["analog0"], 0.0, places=4)
        self.assertGreater(out["analogPos"], 0.5)
        self.assertAlmostEqual(out["analogPos"], -out["analogNeg"], delta=0.02)
        self.assertLessEqual(abs(out["softPeak"]), 1.0)
        self.assertGreater(out["mediumMid"], 0.5)
        self.assertLessEqual(out["hardClip"], 1.0)
        self.assertGreater(out["hardClip"], 0.95)
        # Sinoid wavefold bends back below 1 at high drive
        self.assertLess(out["sinoidFold"], 0.95)
        # 0% wet mix passes dry signal untouched
        self.assertAlmostEqual(out["dryMix"], 0.4, places=4)

    def test_eq_dom_mount_node_drag_wheel_dblclick_and_expanded_modal(self):
        out = _run_node("""
const host = document.createElement('div');
document.body.append(host);
const eqDev = {
  id: 'd_eq', name: 'ACE EQ', kind: 'eq', on: true,
  params: [
    { n: 'Low', v: 0, min: -12, max: 12, unit: 'dB' },
    { n: 'Lo-Mid', v: 0, min: -12, max: 12, unit: 'dB' },
    { n: 'Hi-Mid', v: 0, min: -12, max: 12, unit: 'dB' },
    { n: 'High', v: 0, min: -12, max: 12, unit: 'dB' },
    { n: 'HPF', v: 80, min: 20, max: 400, unit: 'Hz', log: true },
    { n: 'Output', v: 0, min: -12, max: 12, unit: 'dB' },
  ],
};
const track = { id: 't1', name: 'Lead Vocal', devices: [eqDev], meter: { rms: -18, pk: -12, l: -18, r: -18 } };
const handle = HX.stockVis.mount(host, track, eqDev, { deviceIndex: 0 });
const cv = handle.el.querySelector('canvas');
const bands = HX.stockVis.extractEqBands(eqDev).bands;
// Band 2 is Lo-Mid (index 2, freq ~420 Hz, gain 0 -> y = 55)
const b2 = bands[2];
const bx = HX.stockVis.freqToX(b2.freq, 240);
const by = HX.stockVis.dbToY(b2.gain, 110, 18);

// Simulate pointer drag upward (+gain) and right (+freq)
cv.dispatchEvent({ type: 'pointerdown', button: 0, clientX: bx, clientY: by, pointerId: 1, preventDefault() {}, stopPropagation() {} });
cv.dispatchEvent({ type: 'pointermove', button: 0, clientX: bx + 20, clientY: by - 25, pointerId: 1, preventDefault() {}, stopPropagation() {} });
cv.dispatchEvent({ type: 'pointerup', button: 0, clientX: bx + 20, clientY: by - 25, pointerId: 1, preventDefault() {}, stopPropagation() {} });
const gainAfterDrag = eqDev.params[1].v;
const hudTextAfterDrag = handle.el.querySelector('.sv-hud').textContent;

// Wheel adjusts Q
const qBefore = b2.q;
cv.dispatchEvent({ type: 'wheel', clientX: HX.stockVis.freqToX(b2.freq, 240), clientY: HX.stockVis.dbToY(b2.gain, 110, 18), deltaY: -100, preventDefault() {}, stopPropagation() {} });
const qAfterWheel = b2.q;

// Double-click resets gain to 0 dB
cv.dispatchEvent({ type: 'dblclick', clientX: HX.stockVis.freqToX(b2.freq, 240), clientY: HX.stockVis.dbToY(b2.gain, 110, 18), preventDefault() {}, stopPropagation() {} });
const gainAfterReset = eqDev.params[1].v;

// Open Expanded EQ modal via button click
const expBtn = handle.el.querySelector('.sv-expand-btn');
expBtn.click();
const modalCountOpen = document.body.querySelectorAll('.sv-eq-modal').length;
const mountedWhileOpen = HX.stockVis.mountedCount;
document.dispatchKey('Escape');
const modalCountClosed = document.body.querySelectorAll('.sv-eq-modal').length;

handle.destroy();
return {
  kind: handle.kind,
  gainAfterDrag,
  hudTextAfterDrag,
  qBefore,
  qAfterWheel,
  gainAfterReset,
  liveCount: _liveCalls.length,
  commitCount: _commitCalls.length,
  editCount: _editCalls.length,
  modalCountOpen,
  mountedWhileOpen,
  modalCountClosed,
  mountedAfterDestroy: HX.stockVis.mountedCount,
  rafAfterDestroy: HX.stockVis.rafActive,
};
""")
        self.assertEqual(out["kind"], "eq")
        self.assertGreater(out["gainAfterDrag"], 4.0)
        self.assertIn("Band 3", out["hudTextAfterDrag"])
        self.assertGreater(out["qAfterWheel"], out["qBefore"])
        self.assertAlmostEqual(out["gainAfterReset"], 0.0, places=3)
        self.assertGreaterEqual(out["liveCount"], 1)
        self.assertGreaterEqual(out["commitCount"], 1)
        self.assertGreaterEqual(out["editCount"], 1)
        self.assertEqual(out["modalCountOpen"], 1)
        self.assertEqual(out["mountedWhileOpen"], 2)
        self.assertEqual(out["modalCountClosed"], 0)
        self.assertEqual(out["mountedAfterDestroy"], 0)
        self.assertFalse(out["rafAfterDestroy"])

    def test_all_other_device_visualizers_mount_interact_and_cleanup(self):
        out = _run_node("""
const host = document.createElement('div');
document.body.append(host);
const devs = [
  { id: 'c', name: 'ACE Compressor', kind: 'comp', on: true, params: [{ n: 'Threshold', v: -18, min: -40, max: 0, unit: 'dB' }, { n: 'Ratio', v: 4, min: 1, max: 20, unit: ':1' }, { n: 'Makeup', v: 2, min: 0, max: 24, unit: 'dB' }] },
  { id: 'f', name: 'Auto Filter', kind: 'filter', on: true, params: [{ n: 'Cutoff', v: 1200, min: 20, max: 20000, unit: 'Hz' }, { n: 'Resonance', v: 2.5, min: 0.5, max: 12, unit: '' }] },
  { id: 'r', name: 'ACE Reverb', kind: 'reverb', on: true, params: [{ n: 'Size', v: 64, min: 0, max: 100, unit: '%' }, { n: 'Decay', v: 2.4, min: 0.2, max: 10, unit: 's' }, { n: 'Pre-delay', v: 20, min: 0, max: 200, unit: 'ms' }, { n: 'Damping', v: 55, min: 0, max: 100, unit: '%' }, { n: 'Mix', v: 40, min: 0, max: 100, unit: '%' }] },
  { id: 'd', name: 'ACE Delay', kind: 'delay', on: true, params: [{ n: 'Time', v: 0.5, min: 0.125, max: 2, unit: 'beat' }, { n: 'Feedback', v: 35, min: 0, max: 95, unit: '%' }, { n: 'Spread', v: 50, min: 0, max: 100, unit: '%' }] },
  { id: 's', name: 'Saturator', kind: 'sat', on: true, params: [{ n: 'Drive', v: 6, min: 0, max: 24, unit: 'dB' }, { n: 'Bias', v: 15, min: 0, max: 100, unit: '%' }, { n: 'Mix', v: 60, min: 0, max: 100, unit: '%' }] },
  { id: 'm', name: 'Stereo Chorus', kind: 'mod', on: true, params: [{ n: 'Rate', v: 1.2, min: 0.1, max: 8, unit: 'Hz' }, { n: 'Depth', v: 45, min: 0, max: 100, unit: '%' }, { n: 'Feedback', v: 25, min: 0, max: 95, unit: '%' }] },
  { id: 'u', name: 'Utility', kind: 'utility', on: true, params: [{ n: 'Width', v: 100, min: 0, max: 200, unit: '%' }, { n: 'Mono', v: 0, min: 0, max: 1, toggle: true }] },
  { id: 'e', name: 'The Entrancer', kind: 'hx', on: true, params: [{ n: 'Amount', v: 50, min: 0, max: 100, unit: '%' }, { n: 'Sweep', v: 40, min: 0, max: 100, unit: '%' }] },
];
const track = { id: 't2', name: 'Bus', devices: devs, meter: { rms: -12, pk: -6, l: -12, r: -14 } };
const handles = devs.map((d, i) => HX.stockVis.mount(host, track, d, { deviceIndex: i }));

// Exercise Compressor 3 modes + threshold drag
const compH = handles[0];
const segBtns = compH.el.querySelectorAll('.sv-seg-btn');
const compCv = compH.el.querySelector('canvas');
compCv.dispatchEvent({ type: 'pointerdown', button: 0, clientX: 180, clientY: 50, pointerId: 2, preventDefault() {}, stopPropagation() {} });
compCv.dispatchEvent({ type: 'pointerup', button: 0, clientX: 180, clientY: 50, pointerId: 2, preventDefault() {}, stopPropagation() {} });
const thrAfterDrag = devs[0].params[0].v;
segBtns[1].click(); // Activity
segBtns[2].click(); // GR

// Exercise Utility Mono toggle
const utilH = handles[6];
utilH.el.querySelectorAll('.sv-pill')[0].click();
const monoVal = devs[6].params[1].v;

// Advance one rAF frame across all 8 mounted visualizers
const rafFns = Array.from(_rafQueue.values());
rafFns.forEach((fn) => fn(1016));

const mountedPeak = HX.stockVis.mountedCount;
handles.forEach((h) => h.destroy());

return {
  kinds: handles.map((h) => h.kind),
  compSegCount: segBtns.length,
  thrAfterDrag,
  monoVal,
  mountedPeak,
  mountedFinal: HX.stockVis.mountedCount,
  rafFinal: HX.stockVis.rafActive,
};
""")
        self.assertEqual(
            out["kinds"],
            ["comp", "filter", "reverb", "delay", "saturator", "mod", "utility", "entrancer"],
        )
        self.assertEqual(out["compSegCount"], 3)
        self.assertNotEqual(out["thrAfterDrag"], -18)
        self.assertEqual(out["monoVal"], 1)
        self.assertEqual(out["mountedPeak"], 8)
        self.assertEqual(out["mountedFinal"], 0)
        self.assertFalse(out["rafFinal"])

    def test_expanded_eq_full_window_css(self):
        css_text = CSS_PATH.read_text(encoding="utf-8")
        self.assertIn("width: min(980px, 94vw);", css_text)
        self.assertIn("height: min(640px, 88vh);", css_text)
        self.assertIn("flex-direction: column;", css_text)
        self.assertIn(".sv-root.sv-expanded .sv-stage", css_text)
        self.assertIn("flex: 1 1 auto;", css_text)
        self.assertIn("min-height: 320px;", css_text)
        self.assertIn("repeat(8, minmax(0, 1fr))", css_text)

    def test_pro_eq_dsp_48db_adaptive_q_oversampling_and_pitch(self):
        out = _run_node("""
const B = HX.stockVis.biquadDb;
const S = HX.stockVis.sumEqDb;
const effQ = HX.stockVis.effectiveBandQ;
const note = HX.stockVis.freqToNote;
const bellBand = [{ type: 'bell', freq: 1000, gain: 12, q: 1.0, enabled: true }];
const hiBell = [{ type: 'bell', freq: 14000, gain: 6, q: 1.2, enabled: true }];
return {
  eqTypes: HX.stockVis.EQ_TYPES,
  eqModes: HX.stockVis.EQ_MODES,
  lc48Cut: B(200, 'lowcut48', 200, 0, 0.70710678),
  lc48OctBelow: B(100, 'lowcut48', 200, 0, 0.70710678),
  lc12OctBelow: B(100, 'lowcut', 200, 0, 0.70710678),
  lc48Pass: B(4000, 'lowcut48', 200, 0, 0.70710678),
  hc48Cut: B(2000, 'highcut48', 2000, 0, 0.70710678),
  hc48OctAbove: B(4000, 'highcut48', 2000, 0, 0.70710678),
  hc12OctAbove: B(4000, 'highcut', 2000, 0, 0.70710678),
  hc48Pass: B(100, 'highcut48', 2000, 0, 0.70710678),
  qNormal: effQ({ type: 'bell', gain: 12, q: 1.0 }, 100, false),
  qAdapt12: effQ({ type: 'bell', gain: 12, q: 1.0 }, 100, true),
  qAdaptCut: effQ({ type: 'lowcut48', gain: 12, q: 0.71 }, 100, true),
  skirtNormal: S(1500, bellBand, 0, 100, { adaptiveQ: false }),
  skirtAdapt: S(1500, bellBand, 0, 100, { adaptiveQ: true }),
  hi48k: S(18000, hiBell, 0, 100, { sampleRate: 48000 }),
  hi96k: S(18000, hiBell, 0, 100, { sampleRate: 96000 }),
  n220: note(220),
  n440: note(440),
  n1000: note(1000),
};
""")
        self.assertEqual(
            out["eqTypes"],
            ["lowcut48", "lowcut", "lowshelf", "bell", "notch", "highshelf", "highcut", "highcut48"],
        )
        self.assertEqual(out["eqModes"], ["Stereo", "L/R", "M/S"])
        # 48 dB/oct low cut: -3 dB at cutoff, ~-48 dB one octave below (far steeper than 12 dB/oct), 0 dB in passband
        self.assertAlmostEqual(out["lc48Cut"], -3.01, delta=0.25)
        self.assertLess(out["lc48OctBelow"], -44.0)
        self.assertLess(out["lc48OctBelow"], out["lc12OctBelow"] - 30.0)
        self.assertAlmostEqual(out["lc48Pass"], 0.0, delta=0.1)
        # 48 dB/oct high cut: -3 dB at cutoff, ~-48 dB one octave above, 0 dB in passband
        self.assertAlmostEqual(out["hc48Cut"], -3.01, delta=0.25)
        self.assertLess(out["hc48OctAbove"], -44.0)
        self.assertLess(out["hc48OctAbove"], out["hc12OctAbove"] - 30.0)
        self.assertAlmostEqual(out["hc48Pass"], 0.0, delta=0.1)
        # Adaptive Q tightens Q proportionally with boost/cut magnitude and leaves cut filters untouched
        self.assertAlmostEqual(out["qNormal"], 1.0, places=4)
        self.assertAlmostEqual(out["qAdapt12"], 2.0, places=4)
        self.assertAlmostEqual(out["qAdaptCut"], 0.71, places=4)
        self.assertLess(out["skirtAdapt"], out["skirtNormal"] - 1.5)
        # 2x Oversampling (96 kHz) relieves Nyquist cramping near 18 kHz
        self.assertGreater(out["hi96k"], out["hi48k"] + 0.5)
        # Musical pitch note readout
        self.assertEqual(out["n220"], "A3")
        self.assertEqual(out["n440"], "A4")
        self.assertEqual(out["n1000"], "B5")

    def test_expanded_eq_pro_controls_8_bands_sync_and_resize_observer(self):
        out = _run_node("""
window.devicePixelRatio = 2;
const host = document.createElement('div');
document.body.append(host);
const eqDev = {
  id: 'd_pro_eq', name: 'ACE EQ', kind: 'eq', on: true,
  params: [
    { n: 'Low', v: 0, min: -12, max: 12, unit: 'dB' },
    { n: 'Lo-Mid', v: 0, min: -12, max: 12, unit: 'dB' },
    { n: 'Hi-Mid', v: 0, min: -12, max: 12, unit: 'dB' },
    { n: 'High', v: 0, min: -12, max: 12, unit: 'dB' },
    { n: 'HPF', v: 80, min: 20, max: 400, unit: 'Hz', log: true },
    { n: 'Output', v: 0, min: -18, max: 18, unit: 'dB' },
  ],
};
const track = { id: 't_eq', name: 'Master Bus', devices: [eqDev], meter: { rms: -16, pk: -10, l: -16, r: -16 } };
const rackH = HX.stockVis.mount(host, track, eqDev, { deviceIndex: 0 });
const eqState = HX.stockVis.extractEqBands(eqDev);
const initialBandCount = eqState.bands.length;
const initialEnabledStates = eqState.bands.map((b) => b.enabled);

// Open full-window Expanded EQ
const modal = HX.stockVis.openExpandedEq(track, eqDev, { deviceIndex: 0 });
const expRoot = modal.modal.querySelector('.sv-expanded');
const expStage = expRoot.querySelector('.sv-stage');
const expCv = expRoot.querySelector('canvas');

// Verify ResizeObserver observes stage and crisp 2x DPR redraw on resize (flushing RAF-coalesced observer callback)
expStage.clientWidth = 940;
expStage.clientHeight = 410;
const expObserver = _resizeObservers[_resizeObservers.length - 1];
expObserver.trigger();
for (const [id, fn] of Array.from(_rafQueue.entries())) { _rafQueue.delete(id); fn(1016); }
const resizedBitmapW = expCv.width;
const resizedBitmapH = expCv.height;

// Verify 8 color-coded band selector buttons & 1-click toggle of Band 6
const chips = modal.modal.querySelectorAll('.sv-band-chip');
const dots = modal.modal.querySelectorAll('.sv-band-dot');
dots[5].click();
const band6EnabledAfterClick = eqState.bands[5].enabled;

// Select Band 3 (Lo-Mid) and exercise all precision inspector controls
chips[2].click();
const typeSel = modal.modal.querySelector('.sv-eq-type-select');
const typeOptionValues = typeSel.children.map((o) => o.value);
typeSel.value = 'lowcut48';
typeSel.dispatchEvent({ type: 'change' });
const rackTypeSyncedCut = rackH.el.querySelector('.sv-eq-type').textContent;
const gainDisabledOnCut = modal.modal.querySelector('.sv-eq-gain-slider').disabled;

typeSel.value = 'bell';
typeSel.dispatchEvent({ type: 'change' });
const gainEnabledOnBell = !modal.modal.querySelector('.sv-eq-gain-slider').disabled;

// Frequency slider -> sets freq & musical note readout
const freqSlider = modal.modal.querySelector('.sv-eq-freq-slider');
freqSlider.value = '566'; // ~1000 Hz
freqSlider.dispatchEvent({ type: 'input' });
const freqReadout = modal.modal.querySelector('.sv-eq-freq-val').textContent;

// Gain slider -> live HX.live sync to device param
const liveBefore = _liveCalls.length;
const gainSlider = modal.modal.querySelector('.sv-eq-gain-slider');
gainSlider.value = '6.5';
gainSlider.dispatchEvent({ type: 'input' });
const paramGainLive = eqDev.params[1].v;
const liveDelta = _liveCalls.length - liveBefore;

// Q slider -> updates Q
const qSlider = modal.modal.querySelector('.sv-eq-q-slider');
qSlider.value = '700';
qSlider.dispatchEvent({ type: 'input' });
const qAfterSlider = eqState.bands[2].q;

// Output Gain slider -> live HX.live sync
const outSlider = modal.modal.querySelector('.sv-eq-out-slider');
outSlider.value = '-3.5';
outSlider.dispatchEvent({ type: 'input' });
const outParamAfter = eqDev.params[5].v;

// Scale slider -> syncs back to compact rack EQ scale button
const scaleSlider = expRoot.querySelector('.sv-eq-scale-slider');
scaleSlider.value = '150';
scaleSlider.dispatchEvent({ type: 'input' });
const rackScaleSynced = rackH.el.querySelector('.sv-eq-scale').textContent;

// Mode L/R -> shows Edit L / Edit R channel toggle & keeps channel B independent
const modeBtns = expRoot.querySelectorAll('.sv-eq-mode-btn');
const chSeg = expRoot.querySelector('.sv-eq-ch-seg');
const chBtns = expRoot.querySelectorAll('.sv-eq-ch-btn');
const chHiddenInStereo = chSeg.hidden;
modeBtns[1].click(); // L/R
const chVisibleInLR = !chSeg.hidden;
const lrLabels = chBtns.map((b) => b.textContent);
chBtns[1].click(); // Edit R
const gainSliderR = modal.modal.querySelector('.sv-eq-gain-slider');
gainSliderR.value = '-4.0';
gainSliderR.dispatchEvent({ type: 'input' });
const lBandGainUntouched = eqState.bands[2].gain;
const rBandGainSet = eqState.channelB[2].gain;

// Mode M/S -> Edit Mid / Edit Side
modeBtns[2].click(); // M/S
const msLabels = chBtns.map((b) => b.textContent);
modeBtns[0].click(); // back to Stereo

// Toggle Adapt Q, Audition Solo, 2x OS, Spec, Freeze
expRoot.querySelector('.sv-eq-adaptq').click();
expRoot.querySelector('.sv-eq-audition').click();
expRoot.querySelector('.sv-eq-os').click();
expRoot.querySelector('.sv-eq-freeze').click();
const frozenCaptured = !!(eqState.frozenPeaks && eqState.frozenPeaks.length > 2);
const auditionEvents = _emitCalls.filter((c) => c.ev === 'eq-audition').length;
expRoot.querySelector('.sv-eq-spec').click();
const specTurnedOff = eqState.spectrumOn === false;

// Flat Reset resets gains & output to 0 dB
modal.modal.querySelector('.sv-modal-reset').click();
const gainAfterFlat = eqDev.params[1].v;
const outAfterFlat = eqDev.params[5].v;

// Backdrop click closes modal & disconnects ResizeObserver cleanly
modal.backdrop.dispatchEvent({ type: 'pointerdown', target: modal.backdrop });
const modalsAfterBackdrop = document.body.querySelectorAll('.sv-eq-modal').length;
const observerDisconnected = expObserver.disconnected;
const mountedAfterModalClose = HX.stockVis.mountedCount;

rackH.destroy();
return {
  initialBandCount,
  initialEnabledStates,
  resizedBitmapW,
  resizedBitmapH,
  chipCount: chips.length,
  dotCount: dots.length,
  band6EnabledAfterClick,
  typeOptionValues,
  rackTypeSyncedCut,
  gainDisabledOnCut,
  gainEnabledOnBell,
  freqReadout,
  paramGainLive,
  liveDelta,
  qAfterSlider,
  outParamAfter,
  rackScaleSynced,
  chHiddenInStereo,
  chVisibleInLR,
  lrLabels,
  lBandGainUntouched,
  rBandGainSet,
  msLabels,
  adaptiveQOn: eqState.adaptiveQ,
  auditionOn: eqState.audition,
  oversampleOn: eqState.oversample,
  frozenCaptured,
  auditionEvents,
  specTurnedOff,
  gainAfterFlat,
  outAfterFlat,
  modalsAfterBackdrop,
  observerDisconnected,
  mountedAfterModalClose,
  mountedFinal: HX.stockVis.mountedCount,
  rafFinal: HX.stockVis.rafActive,
};
""")
        self.assertEqual(out["initialBandCount"], 8)
        self.assertEqual(out["initialEnabledStates"], [True, True, True, True, True, False, False, False])
        self.assertEqual(out["resizedBitmapW"], 1880)
        self.assertEqual(out["resizedBitmapH"], 820)
        self.assertEqual(out["chipCount"], 8)
        self.assertEqual(out["dotCount"], 8)
        self.assertTrue(out["band6EnabledAfterClick"])
        self.assertEqual(
            out["typeOptionValues"],
            ["lowcut48", "lowcut", "lowshelf", "bell", "notch", "highshelf", "highcut", "highcut48"],
        )
        self.assertIn("LoCut 48", out["rackTypeSyncedCut"])
        self.assertTrue(out["gainDisabledOnCut"])
        self.assertTrue(out["gainEnabledOnBell"])
        self.assertIn("·", out["freqReadout"])
        self.assertAlmostEqual(out["paramGainLive"], 6.5, places=3)
        self.assertGreaterEqual(out["liveDelta"], 1)
        self.assertGreater(out["qAfterSlider"], 3.0)
        self.assertAlmostEqual(out["outParamAfter"], -3.5, places=3)
        self.assertEqual(out["rackScaleSynced"], "150%")
        self.assertTrue(out["chHiddenInStereo"])
        self.assertTrue(out["chVisibleInLR"])
        self.assertEqual(out["lrLabels"], ["Edit L", "Edit R"])
        self.assertAlmostEqual(out["lBandGainUntouched"], 6.5, places=3)
        self.assertAlmostEqual(out["rBandGainSet"], -4.0, places=3)
        self.assertEqual(out["msLabels"], ["Edit Mid", "Edit Side"])
        self.assertTrue(out["adaptiveQOn"])
        self.assertTrue(out["auditionOn"])
        self.assertTrue(out["oversampleOn"])
        self.assertTrue(out["frozenCaptured"])
        self.assertGreaterEqual(out["auditionEvents"], 1)
        self.assertTrue(out["specTurnedOff"])
        self.assertAlmostEqual(out["gainAfterFlat"], 0.0, places=3)
        self.assertAlmostEqual(out["outAfterFlat"], 0.0, places=3)
        self.assertEqual(out["modalsAfterBackdrop"], 0)
        self.assertTrue(out["observerDisconnected"])
        self.assertEqual(out["mountedAfterModalClose"], 1)
        self.assertEqual(out["mountedFinal"], 0)
        self.assertFalse(out["rafFinal"])


if __name__ == "__main__":
    unittest.main()
