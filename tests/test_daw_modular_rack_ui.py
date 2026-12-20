"""Tests for Clean-Room Eurorack Modular Rack UI & Stylesheet (window.HX.modularRack)."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"
DAW_CSS = ROOT / "hypnomix" / "app" / "daw" / "css"
JS_PATH = DAW_JS / "modular_rack.js"
CSS_PATH = DAW_CSS / "modular_rack.css"
NODE = shutil.which("node")

REQUIRED_HW_ASSETS = [
    "../assets/hw/panel-aluminum.webp",
    "../assets/hw/panel-silver.webp",
    "../assets/hw/cheek-walnut.webp",
    "../assets/hw/knob-cnc-dark.webp",
    "../assets/hw/knob-cnc-silver.webp",
    "../assets/hw/jack-35mm.webp",
    "../assets/hw/lamp-amber.webp",
]

TEN_MODULES = ["seq", "vco", "lfo", "adsr", "vcf", "drums", "delay", "reverb", "mixer", "crt"]


def _run_node(body: str):
    """Run modular_rack.js inside a lightweight Node.js DOM VM with mocked modularAudio & modularCables."""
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
    setTransform: noop,
    clearRect: () => ops.push('clearRect'),
    beginPath: noop,
    closePath: noop,
    moveTo: noop,
    lineTo: noop,
    stroke: () => ops.push('stroke'),
    fill: () => ops.push('fill'),
    arc: () => ops.push('arc'),
    fillRect: () => ops.push('fillRect'),
    strokeRect: noop,
    fillText: (txt) => ops.push('fillText:' + txt),
    save: noop,
    restore: noop,
    setLineDash: noop,
  }}, {{
    get(t, k) {{ return k in t ? t[k] : noop; }},
    set(t, k, v) {{ t[k] = v; return true; }},
  }});
}}

function matchesSingle(el, sel) {{
  let rest = sel.trim();
  const tagMatch = rest.match(/^([a-z0-9-]+)/i);
  if (tagMatch) {{
    if (el.tagName.toLowerCase() !== tagMatch[1].toLowerCase()) return false;
    rest = rest.slice(tagMatch[0].length);
  }}
  while (rest.length) {{
    if (rest[0] === '.') {{
      const m = rest.slice(1).match(/^([a-z0-9_-]+)/i);
      if (!m || !el.classList.contains(m[1])) return false;
      rest = rest.slice(1 + m[1].length);
    }} else if (rest[0] === '#') {{
      const m = rest.slice(1).match(/^([a-z0-9_-]+)/i);
      if (!m || el.id !== m[1]) return false;
      rest = rest.slice(1 + m[1].length);
    }} else if (rest[0] === '[') {{
      const end = rest.indexOf(']');
      if (end < 0) return false;
      const expr = rest.slice(1, end);
      const eq = expr.indexOf('=');
      if (eq < 0) {{
        if (el.getAttribute(expr) === null) return false;
      }} else {{
        const k = expr.slice(0, eq).trim();
        const v = expr.slice(eq + 1).trim().replace(/^['"]|['"]$/g, '');
        if (el.getAttribute(k) !== v) return false;
      }}
      rest = rest.slice(end + 1);
    }} else {{
      return false;
    }}
  }}
  return true;
}}

function matchesChain(el, parts) {{
  if (!matchesSingle(el, parts[parts.length - 1])) return false;
  let cur = el.parentNode;
  for (let i = parts.length - 2; i >= 0; i--) {{
    while (cur && cur.nodeType === 1 && !matchesSingle(cur, parts[i])) {{
      cur = cur.parentNode;
    }}
    if (!cur || cur.nodeType !== 1) return false;
    cur = cur.parentNode;
  }}
  return true;
}}

function matches(el, sel) {{
  return sel.split(',').some((part) => {{
    const chain = part.trim().split(/\\s+/).filter(Boolean);
    return chain.length > 0 && matchesChain(el, chain);
  }});
}}

function makeEl(tag, ns) {{
  const attrs = Object.create(null);
  const listeners = Object.create(null);
  const styleMap = Object.create(null);
  let _value = '';
  const el = {{
    nodeType: 1,
    namespaceURI: ns || 'http://www.w3.org/1999/xhtml',
    tagName: String(tag || 'DIV').toUpperCase(),
    children: [],
    childNodes: [],
    parentNode: null,
    textContent: '',
    hidden: false,
    disabled: false,
    id: '',
    width: 240,
    height: 120,
    clientWidth: 240,
    clientHeight: 120,
    classList: makeClassList(),
    style: new Proxy(styleMap, {{
      get(t, k) {{
        if (k === 'setProperty') return (pk, pv) => {{ t[pk] = String(pv); }};
        if (k === 'getPropertyValue') return (pk) => t[pk] || '';
        return t[k] || '';
      }},
      set(t, k, v) {{ t[k] = String(v); return true; }},
    }}),
    get value() {{
      if (el.tagName === 'SELECT' && !_value && el.children.length) return el.children[0].value;
      return _value;
    }},
    set value(v) {{ _value = String(v); }},
    get options() {{ return el.children.filter((c) => c.tagName === 'OPTION'); }},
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
    setAttribute(k, v) {{
      attrs[k] = String(v);
      if (k === 'id') el.id = String(v);
      if (k === 'class') String(v).split(/\\s+/).filter(Boolean).forEach((c) => el.classList.add(c));
      if (k === 'value') _value = String(v);
    }},
    getAttribute(k) {{ return k in attrs ? attrs[k] : null; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{
      if (!listeners[ev]) return;
      listeners[ev] = listeners[ev].filter((f) => f !== fn);
    }},
    dispatchEvent(ev) {{
      const event = Object.assign({{ target: el, preventDefault() {{}}, stopPropagation() {{}} }}, ev);
      const list = (listeners[event.type] || []).slice();
      list.forEach((fn) => fn(event));
    }},
    click() {{ el.dispatchEvent({{ type: 'click', button: 0, detail: 1 }}); }},
    focus() {{ doc.activeElement = el; }},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: el.clientWidth, height: el.clientHeight }}; }},
    setPointerCapture() {{}},
    getContext() {{ return (el._ctx = el._ctx || makeCanvasCtx()); }},
    querySelector(sel) {{ return el.querySelectorAll(sel)[0] || null; }},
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
  }};
  return el;
}}

const docListeners = Object.create(null);
const winListeners = Object.create(null);
const doc = {{
  hidden: false,
  activeElement: null,
  documentElement: {{
    nodeType: 1,
    getAttribute: () => 'dark',
    children: [],
  }},
  body: null,
  createElement: (tag) => makeEl(tag),
  createElementNS: (ns, tag) => makeEl(tag, ns),
  createTextNode: (t) => ({{ nodeType: 3, textContent: String(t), parentNode: null }}),
  getElementById: (id) => (id === 'app' ? appEl : null),
  addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
  removeEventListener: (ev, fn) => {{ if (docListeners[ev]) docListeners[ev] = docListeners[ev].filter((f) => f !== fn); }},
  dispatchKey(type, opts) {{
    const ev = Object.assign({{ type, preventDefault() {{}}, stopPropagation() {{}}, target: doc.body }}, opts);
    (docListeners[type] || []).slice().forEach((fn) => fn(ev));
  }},
}};
doc.body = makeEl('body');
doc.body.parentNode = doc.documentElement;
const appEl = makeEl('div');
appEl.id = 'app';
appEl.dataset = {{ view: 'modular' }};

let rafSeq = 0;
const rafQueue = new Map();
const resizeObservers = [];
class MockResizeObserver {{
  constructor(cb) {{ this.cb = cb; this.disconnected = false; resizeObservers.push(this); }}
  observe() {{}}
  unobserve() {{}}
  disconnect() {{ this.disconnected = true; }}
  trigger() {{ if (!this.disconnected) this.cb([]); }}
}}

const defaultSteps = Array.from({{ length: 16 }}, (_, i) => ({{
  gate: i % 4 === 0,
  note: 48 + (i % 5),
  accent: i === 0,
  slide: i === 7,
}}));

const defaultParams = {{
  seq: {{ bpm: 120, swing: 0, gateLen: 65, octave: 0 }},
  vco: {{ waveform: 'saw', coarse: 0, fine: 0, pw: 50, sub: 35, detune: 15, fmAmt: 0 }},
  lfo: {{ rate: 2.2, shape: 'sine', depth: 65, phase: 0 }},
  adsr: {{ attack: 0.015, decay: 0.32, sustain: 65, release: 0.45 }},
  vcf: {{ cutoff: 1800, resonance: 32, drive: 15, envAmt: 35, slope: '24dB', mode: 'LP' }},
  drums: {{ kickPitch: 52, kickDecay: 0.4, snareTone: 185, snareSnappy: 60, hatDecay: 0.12, level: 80 }},
  delay: {{ time: 320, feedback: 42, tone: 4800, mod: 20, mix: 28, pingPong: true }},
  reverb: {{ size: 62, decay: 2.6, damp: 6200, preDelay: 18, mix: 25 }},
  mixer: {{ ch1: 80, ch2: 75, ch3: 60, ch4: 50, mute1: false, mute2: false, mute3: false, mute4: false, drive: 15, level: 82 }},
  crt: {{ gain: 1.0, persistence: 45 }},
}};

const builtinPresets = [
  {{ id: 'acid-bass', name: 'Acid Bassline', builtin: true }},
  {{ id: 'berlin-arp', name: 'Berlin Sequence', builtin: true }},
  {{ id: 'dub-chord', name: 'Dub Echo Pad', builtin: true }},
  {{ id: 'electro-kit', name: 'Electro Drum Lead', builtin: true }},
  {{ id: 'ambient-drone', name: 'CRT Ambient Drone', builtin: true }},
];

let audioRunning = false;
let seqPlaying = false;
let currentState = {{
  params: JSON.parse(JSON.stringify(defaultParams)),
  steps: JSON.parse(JSON.stringify(defaultSteps)),
  cables: [{{ id: 'c1', from: 'vco.out', to: 'vcf.in' }}],
  preset: 'acid-bass',
}};
const userPresets = [];
const audioSubs = {{}};
const audioLog = [];

const modularAudio = {{
  MODULES: {json.dumps(TEN_MODULES)},
  PRESETS: builtinPresets,
  init() {{ audioLog.push('init'); }},
  startAudio() {{ audioRunning = true; audioLog.push('startAudio'); }},
  stopAudio() {{ audioRunning = false; audioLog.push('stopAudio'); }},
  isRunning() {{ return audioRunning; }},
  isPlaying() {{ return seqPlaying; }},
  setPlaying(b) {{ seqPlaying = !!b; audioLog.push('setPlaying:' + seqPlaying); }},
  getState() {{ return JSON.parse(JSON.stringify(currentState)); }},
  loadState(obj) {{ currentState = JSON.parse(JSON.stringify(obj)); audioLog.push('loadState'); }},
  exportJSON() {{ return JSON.stringify(currentState, null, 2); }},
  importJSON(str) {{ currentState = JSON.parse(str); audioLog.push('importJSON'); }},
  getParam(m, p) {{ return currentState.params[m] ? currentState.params[m][p] : undefined; }},
  setParam(m, p, v) {{
    if (!currentState.params[m]) currentState.params[m] = {{}};
    currentState.params[m][p] = v;
    audioLog.push('setParam:' + m + '.' + p + '=' + v);
  }},
  getSteps() {{ return JSON.parse(JSON.stringify(currentState.steps)); }},
  setStep(i, patch) {{ Object.assign(currentState.steps[i], patch); audioLog.push('setStep:' + i); }},
  getCables() {{ return currentState.cables.slice(); }},
  addCable(a, b) {{ const c = {{ id: 'c_' + (currentState.cables.length + 1), from: a, to: b }}; currentState.cables.push(c); return c; }},
  removeCable(id) {{ currentState.cables = currentState.cables.filter((c) => c.id !== id); }},
  removeCablesAtJack(addr) {{ currentState.cables = currentState.cables.filter((c) => c.from !== addr && c.to !== addr); }},
  clearCables() {{ currentState.cables = []; audioLog.push('clearCables'); }},
  canConnect() {{ return true; }},
  loadPreset(id) {{
    currentState.preset = id;
    if (id === 'berlin-arp') currentState.params.vcf.cutoff = 4200;
    audioLog.push('loadPreset:' + id);
  }},
  getAllPresets() {{ return builtinPresets.concat(userPresets); }},
  saveUserPreset(name) {{
    const p = {{ id: 'user_' + name, name, user: true, state: JSON.parse(JSON.stringify(currentState)) }};
    userPresets.push(p);
    return p;
  }},
  deleteUserPreset(id) {{
    const idx = userPresets.findIndex((p) => p.id === id);
    if (idx >= 0) userPresets.splice(idx, 1);
  }},
  noteOn(n, v) {{ audioLog.push('noteOn:' + n + ':' + v); }},
  noteOff(n) {{ audioLog.push('noteOff:' + n); }},
  triggerDrum(voice, accent) {{ audioLog.push('triggerDrum:' + voice + ':' + accent); }},
  getFilterResponse(n) {{
    audioLog.push('getFilterResponse:' + n);
    return Array.from({{ length: n }}, (_, i) => -0.3 * i);
  }},
  getTelemetry() {{
    audioLog.push('getTelemetry');
    return {{
      waveform: Array.from({{ length: 64 }}, (_, i) => Math.sin((i / 64) * Math.PI * 2) * 0.7),
      fft: Array.from({{ length: 32 }}, (_, i) => Math.max(0, 0.9 - i * 0.025)),
      vuL: 0.62,
      vuR: 0.58,
      step: 3,
    }};
  }},
  on(ev, fn) {{ (audioSubs[ev] = audioSubs[ev] || []).push(fn); }},
  off(ev, fn) {{ if (audioSubs[ev]) audioSubs[ev] = audioSubs[ev].filter((f) => f !== fn); }},
}};

const cableOverlayCalls = [];
const modularCables = {{
  NODES_PER_CABLE: 22,
  MAX_HISTORY: 50,
  SIGNAL_COLORS: {{ audio: '#f5a623', cv: '#38bdf8', gate: '#4ade80' }},
  createHistory(max) {{
    let stack = [];
    let cursor = -1;
    return {{
      push(s) {{
        stack = stack.slice(0, cursor + 1);
        stack.push(JSON.parse(JSON.stringify(s)));
        if (stack.length > max) stack.shift();
        cursor = stack.length - 1;
      }},
      canUndo() {{ return cursor > 0; }},
      canRedo() {{ return cursor >= 0 && cursor < stack.length - 1; }},
      undo() {{ if (cursor <= 0) return null; cursor -= 1; return JSON.parse(JSON.stringify(stack[cursor])); }},
      redo() {{ if (cursor >= stack.length - 1) return null; cursor += 1; return JSON.parse(JSON.stringify(stack[cursor])); }},
      clear() {{ stack = []; cursor = -1; }},
      size() {{ return stack.length; }},
      index() {{ return cursor; }},
    }};
  }},
  createOverlay(canvasEl, rackEl, opts) {{
    cableOverlayCalls.push({{ hasCanvas: !!canvasEl, hasRack: !!rackEl, opts }});
    return {{
      updatePositions() {{ cableOverlayCalls.push('updatePositions'); }},
      setOpacity(v) {{ cableOverlayCalls.push('setOpacity:' + v); }},
      setSlack(v) {{ cableOverlayCalls.push('setSlack:' + v); }},
      destroy() {{ cableOverlayCalls.push('destroy'); }},
    }};
  }},
}};

const hxSubs = {{}};
const copiedTexts = [];
const ctx = {{
  window: null,
  document: doc,
  performance: {{ now: () => 1234 }},
  devicePixelRatio: 1,
  ResizeObserver: MockResizeObserver,
  requestAnimationFrame: (fn) => {{ const id = ++rafSeq; rafQueue.set(id, fn); return id; }},
  cancelAnimationFrame: (id) => {{ rafQueue.delete(id); }},
  setTimeout, clearTimeout,
  navigator: {{ clipboard: {{ writeText: (t) => {{ copiedTexts.push(t); return Promise.resolve(); }} }} }},
  addEventListener: (ev, fn) => {{ (winListeners[ev] = winListeners[ev] || []).push(fn); }},
  removeEventListener: (ev, fn) => {{ if (winListeners[ev]) winListeners[ev] = winListeners[ev].filter((f) => f !== fn); }},
  Float32Array, Math, Object, Array, JSON, Number, String, Set, Map, RegExp, Date, Error, Promise,
  HX: {{
    S: {{ session: {{ tempo: 128 }}, ui: {{ view: 'modular' }} }},
    T: {{ playing: true }},
    modularAudio,
    modularCables,
    on: (ev, fn) => {{ (hxSubs[ev] = hxSubs[ev] || []).push(fn); return () => {{ hxSubs[ev] = hxSubs[ev].filter((f) => f !== fn); }}; }},
    emit: (ev, data) => {{ (hxSubs[ev] || []).slice().forEach((f) => f(data)); }},
    toast: () => {{}},
  }},
  _audioLog: audioLog,
  _cableOverlayCalls: cableOverlayCalls,
  _copiedTexts: copiedTexts,
  _resizeObservers: resizeObservers,
  _rafQueue: rafQueue,
  _makeEl: makeEl,
  _doc: doc,
  _audioSubs: audioSubs,
}};
ctx.window = ctx;

vm.runInNewContext(fs.readFileSync({json.dumps(str(JS_PATH))}, 'utf8'), ctx);
const res = vm.runInNewContext(`(() => {{
{body}
}})()`, ctx);
console.log(JSON.stringify(res));
"""
    proc = subprocess.run([NODE, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(15))
    if proc.returncode != 0:
        raise AssertionError(f"Node VM failed:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}")
    return json.loads(proc.stdout.strip())


class TestModularRackUI(unittest.TestCase):
    @unittest.skipUnless(NODE, "node is required to check JS syntax")
    def test_js_syntax(self):
        proc = subprocess.run([NODE, "--check", str(JS_PATH)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(proc.returncode, 0, f"node --check failed: {proc.stderr}")

    def test_strict_csp_and_repo_hygiene(self):
        from tests.test_dawfix_frontend import Escaping, html_sinks
        from tests.test_repo_rules import names_in

        js_text = JS_PATH.read_text(encoding="utf-8")
        css_text = CSS_PATH.read_text(encoding="utf-8")

        self.assertNotIn("innerHTML", js_text)
        self.assertNotIn("outerHTML", js_text)
        self.assertNotIn("insertAdjacentHTML", js_text)
        self.assertNotIn("window.prompt", js_text)
        self.assertNotIn("eval(", js_text)
        self.assertNotIn("new Function", js_text)
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", js_text), "inline event handler attribute found")
        self.assertIsNone(re.search(r"""setAttribute\(\s*['"]on""", js_text), "setAttribute('on...') found")
        self.assertEqual(html_sinks(js_text), [], "unexpected HTML sink in modular_rack.js")
        self.assertEqual(Escaping().bad_in(JS_PATH.name, js_text), [])
        self.assertEqual(names_in(js_text), set(), "disallowed commercial brand name in modular_rack.js")
        self.assertEqual(names_in(css_text), set(), "disallowed commercial brand name in modular_rack.css")

    def test_css_references_all_7_hw_assets_and_supports_ui_scale(self):
        css_text = CSS_PATH.read_text(encoding="utf-8")
        for asset in REQUIRED_HW_ASSETS:
            self.assertIn(asset, css_text, f"Missing hardware asset reference: {asset}")

        self.assertIn("--ui-scale", css_text)
        self.assertIn("clamp(", css_text)
        self.assertIn("calc(", css_text)
        self.assertIn(".view-modular", css_text)
        self.assertIn(".mr-cheek-l", css_text)
        self.assertIn(".mr-cheek-r", css_text)
        self.assertIn(".mr-pilot-lamp", css_text)
        self.assertIn(".mr-cable-canvas", css_text)
        self.assertIn(".mr-kbd", css_text)
        self.assertIn(".mr-kbd[hidden]", css_text)
        self.assertIn('[data-theme="light"]', css_text)
        self.assertIn('[data-theme="paper"]', css_text)

    @unittest.skipUnless(NODE, "node is required to mount modularRack in DOM VM")
    def test_mount_renders_all_modules_jacks_toolbar_canvases_and_kbd(self):
        out = _run_node("""
const container = _makeEl('section');
_doc.body.append(container);
HX.modularRack.mount(container);

const modules = container.querySelectorAll('.mr-mod').map((m) => m.getAttribute('data-module'));
const jacks = container.querySelectorAll('[data-jack]').map((j) => ({
  addr: j.getAttribute('data-jack'),
  dir: j.getAttribute('data-dir'),
  sig: j.getAttribute('data-sig'),
}));
const seqSteps = container.querySelectorAll('.mr-seq-cell').length;
const drumPads = container.querySelectorAll('.mr-drum-pad').length;
const mixerChannels = container.querySelectorAll('.mr-mix-ch').length;
const kbdKeys = container.querySelectorAll('.mr-kbd-key').length;
const presetOpts = container.querySelector('.mr-preset-select').options.map((o) => o.value);
const vcfOps = container.querySelector('.mr-vcf-canvas').getContext('2d').ops.length;
const crtOps = container.querySelector('.mr-crt-canvas').getContext('2d').ops.length;
const adsrPolys = container.querySelectorAll('.mr-adsr-line').length;

return {
  isMounted: HX.modularRack.isMounted(),
  modules,
  jackCount: jacks.length,
  jacksSample: jacks.slice(0, 6),
  hasPower: !!container.querySelector('.mr-power-btn'),
  hasPilotLamp: !!container.querySelector('.mr-pilot-lamp'),
  hasPlay: !!container.querySelector('.mr-play-btn'),
  hasExport: !!container.querySelector('.mr-export-btn'),
  hasImport: !!container.querySelector('.mr-import-btn'),
  hasUndo: !!container.querySelector('.mr-undo-btn'),
  hasRedo: !!container.querySelector('.mr-redo-btn'),
  hasCableCanvas: !!container.querySelector('.mr-cable-canvas'),
  hasKbdToggle: !!container.querySelector('.mr-kbd-toggle-btn'),
  kbdHiddenDefault: !!container.querySelector('.mr-kbd').hidden,
  kbdVisibleApiDefault: HX.modularRack.isKeyboardVisible(),
  seqSteps,
  drumPads,
  mixerChannels,
  kbdKeys,
  presetOpts,
  vcfOps,
  crtOps,
  adsrPolys,
  overlayStarted: _cableOverlayCalls.some((c) => c && c.hasCanvas && c.hasRack),
};
""")
        self.assertTrue(out["isMounted"])
        self.assertEqual(out["modules"], TEN_MODULES)
        self.assertGreaterEqual(out["jackCount"], 30)
        for j in out["jacksSample"]:
            self.assertIn(".", j["addr"])
            self.assertIn(j["dir"], ("in", "out"))
            self.assertIn(j["sig"], ("audio", "cv", "gate"))
        self.assertTrue(out["hasPower"])
        self.assertTrue(out["hasPilotLamp"])
        self.assertTrue(out["hasPlay"])
        self.assertTrue(out["hasExport"])
        self.assertTrue(out["hasImport"])
        self.assertTrue(out["hasUndo"])
        self.assertTrue(out["hasRedo"])
        self.assertTrue(out["hasCableCanvas"])
        self.assertTrue(out["hasKbdToggle"])
        self.assertTrue(out["kbdHiddenDefault"])
        self.assertFalse(out["kbdVisibleApiDefault"])
        self.assertEqual(out["seqSteps"], 16)
        self.assertEqual(out["drumPads"], 3)
        self.assertEqual(out["mixerChannels"], 4)
        self.assertEqual(out["kbdKeys"], 25)
        self.assertEqual(len(out["presetOpts"]), 5)
        self.assertGreater(out["vcfOps"], 0)
        self.assertGreater(out["crtOps"], 0)
        self.assertEqual(out["adsrPolys"], 1)
        self.assertTrue(out["overlayStarted"])

    @unittest.skipUnless(NODE, "node is required to test interactions in DOM VM")
    def test_interactions_undo_redo_presets_json_io_and_unmount(self):
        out = _run_node("""
const container = _makeEl('section');
_doc.body.append(container);
HX.modularRack.mount(container);

const powerBtn = container.querySelector('.mr-power-btn');
const pilotLamp = container.querySelector('.mr-pilot-lamp');
powerBtn.click();
const powerOn = pilotLamp.classList.contains('is-on');

const playBtn = container.querySelector('.mr-play-btn');
playBtn.click();
const playingOn = playBtn.classList.contains('is-playing');

// Knob keyboard change pushes undoable history
const cutoffKnob = container.querySelector('[data-module="vcf"][data-param="cutoff"]');
const initialCutoff = HX.modularAudio.getParam('vcf', 'cutoff');
cutoffKnob.dispatchEvent({ type: 'keydown', key: 'ArrowUp', shiftKey: false });
const changedCutoff = HX.modularAudio.getParam('vcf', 'cutoff');

const canUndoAfterKnob = HX.modularRack.getHistory().canUndo();
const undone = HX.modularRack.undo();
const cutoffAfterUndo = HX.modularAudio.getParam('vcf', 'cutoff');
const redone = HX.modularRack.redo();
const cutoffAfterRedo = HX.modularAudio.getParam('vcf', 'cutoff');

// Cmd+Z / Shift+Cmd+Z shortcut sync
_doc.dispatchKey('keydown', { key: 'z', metaKey: true });
const cutoffAfterShortcutUndo = HX.modularAudio.getParam('vcf', 'cutoff');
_doc.dispatchKey('keydown', { key: 'z', metaKey: true, shiftKey: true });
const cutoffAfterShortcutRedo = HX.modularAudio.getParam('vcf', 'cutoff');

// Preset selection + Save User Preset inline bar (no window.prompt)
const presetSel = container.querySelector('.mr-preset-select');
presetSel.value = 'berlin-arp';
presetSel.dispatchEvent({ type: 'change' });
const cutoffAfterPreset = HX.modularAudio.getParam('vcf', 'cutoff');

container.querySelector('.mr-save-preset-btn').click();
const inlineInput = container.querySelector('.mr-inline-input');
inlineInput.value = 'My Test Patch';
container.querySelector('.mr-inline-bar .is-accent').click();
const presetsAfterSave = HX.modularAudio.getAllPresets().map((p) => p.name);

// Export JSON + Import JSON
container.querySelector('.mr-export-btn').click();
const exportedCount = _copiedTexts.length;

container.querySelector('.mr-import-btn').click();
const ta = container.querySelector('.mr-inline-textarea');
const customPatch = HX.modularAudio.getState();
customPatch.params.vcf.cutoff = 777;
ta.value = JSON.stringify(customPatch);
container.querySelector('.mr-inline-bar .is-accent').click();
const cutoffAfterImport = HX.modularAudio.getParam('vcf', 'cutoff');

// Mini-keyboard toggle button reveals and hides .mr-kbd cleanly
const kbdStrip = container.querySelector('.mr-kbd');
const kbdToggle = container.querySelector('.mr-kbd-toggle-btn');
const kbdInitiallyHidden = !!kbdStrip.hidden;
kbdToggle.click();
const kbdVisibleAfterClick = !kbdStrip.hidden && HX.modularRack.isKeyboardVisible();
const kbdTogglePressed = kbdToggle.getAttribute('aria-pressed');
kbdToggle.click();
const kbdHiddenAfterSecondClick = !!kbdStrip.hidden && !HX.modularRack.isKeyboardVisible();

// Drum pad + mini-keyboard + CRT mode switch + sequencer + mixer + cable controls
container.querySelector('[data-drum-voice="kick"]').dispatchEvent({ type: 'pointerdown', button: 0 });
const c3Key = container.querySelector('[data-midi="48"]');
c3Key.dispatchEvent({ type: 'pointerdown', button: 0 });
const keyActive = c3Key.classList.contains('is-active');
container.querySelector('[data-crt-mode="fft"]').click();
const fftActive = container.querySelector('[data-crt-mode="fft"]').classList.contains('on');

const seqGate0 = container.querySelector('.mr-seq-cell .mr-seq-gate');
const gateBefore = seqGate0.getAttribute('aria-pressed');
seqGate0.click();
const gateAfter = seqGate0.getAttribute('aria-pressed');
container.querySelector('.mr-seq-cell .mr-seq-dot.is-acc').click();
container.querySelector('.mr-seq-cell .mr-seq-dot.is-slide').click();

const mute1 = container.querySelector('.mr-mute-btn');
mute1.click();
const mute1Pressed = mute1.getAttribute('aria-pressed');

container.querySelector('.mr-clear-cables-btn').click();
const cablesAfterClear = HX.modularAudio.getCables().length;
HX.modularRack.undo();
const cablesAfterUndoClear = HX.modularAudio.getCables().length;

_resizeObservers.forEach((ro) => ro.trigger());

// Unmount cleanup
HX.modularRack.unmount();
return {
  powerOn,
  playingOn,
  initialCutoff,
  changedCutoff,
  canUndoAfterKnob,
  undone,
  cutoffAfterUndo,
  redone,
  cutoffAfterRedo,
  cutoffAfterShortcutUndo,
  cutoffAfterShortcutRedo,
  cutoffAfterPreset,
  presetsAfterSave,
  exportedCount,
  cutoffAfterImport,
  kbdInitiallyHidden,
  kbdVisibleAfterClick,
  kbdTogglePressed,
  kbdHiddenAfterSecondClick,
  keyActive,
  fftActive,
  gateBefore,
  gateAfter,
  mute1Pressed,
  cablesAfterClear,
  cablesAfterUndoClear,
  resizeUpdated: _cableOverlayCalls.includes('updatePositions'),
  drumCalled: _audioLog.some((l) => l.startsWith('triggerDrum:kick')),
  noteOnCalled: _audioLog.some((l) => l.startsWith('noteOn:48')),
  noteOffCalledOnUnmount: _audioLog.some((l) => l === 'noteOff:48'),
  mountedAfterUnmount: HX.modularRack.isMounted(),
  childrenAfterUnmount: container.children.length,
  overlayDestroyed: _cableOverlayCalls.includes('destroy'),
};
""")
        self.assertTrue(out["powerOn"])
        self.assertTrue(out["playingOn"])
        self.assertNotEqual(out["changedCutoff"], out["initialCutoff"])
        self.assertTrue(out["canUndoAfterKnob"])
        self.assertTrue(out["undone"])
        self.assertEqual(out["cutoffAfterUndo"], out["initialCutoff"])
        self.assertTrue(out["redone"])
        self.assertEqual(out["cutoffAfterRedo"], out["changedCutoff"])
        self.assertEqual(out["cutoffAfterShortcutUndo"], out["initialCutoff"])
        self.assertEqual(out["cutoffAfterShortcutRedo"], out["changedCutoff"])
        self.assertEqual(out["cutoffAfterPreset"], 4200)
        self.assertIn("My Test Patch", out["presetsAfterSave"])
        self.assertEqual(out["exportedCount"], 1)
        self.assertEqual(out["cutoffAfterImport"], 777)
        self.assertTrue(out["kbdInitiallyHidden"])
        self.assertTrue(out["kbdVisibleAfterClick"])
        self.assertEqual(out["kbdTogglePressed"], "true")
        self.assertTrue(out["kbdHiddenAfterSecondClick"])
        self.assertTrue(out["keyActive"])
        self.assertTrue(out["fftActive"])
        self.assertNotEqual(out["gateBefore"], out["gateAfter"])
        self.assertEqual(out["mute1Pressed"], "true")
        self.assertEqual(out["cablesAfterClear"], 0)
        self.assertGreater(out["cablesAfterUndoClear"], 0)
        self.assertTrue(out["resizeUpdated"])
        self.assertTrue(out["drumCalled"])
        self.assertTrue(out["noteOnCalled"])
        self.assertTrue(out["noteOffCalledOnUnmount"])
        self.assertFalse(out["mountedAfterUnmount"])
        self.assertEqual(out["childrenAfterUnmount"], 0)
        self.assertTrue(out["overlayDestroyed"])


if __name__ == "__main__":
    unittest.main()
