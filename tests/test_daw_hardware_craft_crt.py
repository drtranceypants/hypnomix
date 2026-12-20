"""Tests for Hardware Craft CSS & P31 Phosphor CRT Metering/Scope Widget (window.HX.crtMeters)."""
import json
import re
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"
DAW_CSS = ROOT / "hypnomix" / "app" / "daw" / "css"
JS_PATH = DAW_JS / "crt_meters.js"
CSS_PATH = DAW_CSS / "hardware_craft.css"


def _run_node(body: str):
    """Run a Node script with crt_meters.js loaded into a lightweight DOM + Canvas VM."""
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

function assertFiniteCoords(op, vals) {{
  for (const v of vals) {{
    if (typeof v !== 'number' || !Number.isFinite(v)) {{
      throw new Error('Non-finite canvas coordinate in ' + op + ': ' + JSON.stringify(vals));
    }}
  }}
}}

function makeCanvasCtx() {{
  const ops = [];
  const noop = () => {{}};
  return new Proxy({{
    ops,
    setTransform: noop,
    clearRect: (...a) => {{ assertFiniteCoords('clearRect', a); ops.push('clearRect'); }},
    beginPath: noop,
    closePath: noop,
    moveTo: (x, y) => {{ assertFiniteCoords('moveTo', [x, y]); ops.push('moveTo'); }},
    lineTo: (x, y) => {{ assertFiniteCoords('lineTo', [x, y]); ops.push('lineTo'); }},
    stroke: () => ops.push('stroke'),
    fill: () => ops.push('fill'),
    arc: (x, y, r, s, e) => {{ assertFiniteCoords('arc', [x, y, r, s, e]); ops.push('arc'); }},
    fillRect: (x, y, w, h) => {{ assertFiniteCoords('fillRect', [x, y, w, h]); ops.push('fillRect'); }},
    strokeRect: (x, y, w, h) => {{ assertFiniteCoords('strokeRect', [x, y, w, h]); ops.push('strokeRect'); }},
    fillText: (txt, x, y) => {{ assertFiniteCoords('fillText', [x, y]); ops.push('fillText'); }},
    createRadialGradient: (x0, y0, r0, x1, y1, r1) => {{
      assertFiniteCoords('createRadialGradient', [x0, y0, r0, x1, y1, r1]);
      return {{ addColorStop: noop }};
    }},
    save: noop,
    restore: noop,
    setLineDash: noop,
  }}, {{
    get(t, k) {{ return k in t ? t[k] : noop; }},
    set(t, k, v) {{ t[k] = v; return true; }},
  }});
}}

function matchesSel(el, sel) {{
  if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
  return el.tagName.toLowerCase() === sel.toLowerCase();
}}

function makeEl(tag) {{
  const attrs = Object.create(null);
  const listeners = Object.create(null);
  const styleMap = Object.create(null);
  const dataset = new Proxy({{}}, {{
    get(t, k) {{ return t[k]; }},
    set(t, k, v) {{
      t[k] = String(v);
      const attrName = 'data-' + String(k).replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
      attrs[attrName] = String(v);
      return true;
    }},
  }});
  const el = {{
    nodeType: 1,
    tagName: String(tag || 'DIV').toUpperCase(),
    children: [],
    childNodes: [],
    parentNode: null,
    get textContent() {{
      return el.childNodes.map((c) => (c.nodeType === 3 ? c.textContent : c.textContent || '')).join('');
    }},
    set textContent(v) {{
      el.children.length = 0;
      el.childNodes.length = 0;
      if (v !== '' && v != null) {{
        el.childNodes.push({{ nodeType: 3, textContent: String(v), parentNode: el }});
      }}
    }},
    hidden: false,
    width: 120,
    height: 68,
    clientWidth: 120,
    clientHeight: 68,
    dataset,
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
        if (node.parentNode && node.parentNode.removeChild) node.parentNode.removeChild(node);
        node.parentNode = el;
        el.children.push(node);
        el.childNodes.push(node);
      }});
    }},
    prepend(...kids) {{
      const list = kids.flat().filter((k) => k != null && k !== false);
      for (let i = list.length - 1; i >= 0; i--) {{
        const k = list[i];
        const node = typeof k === 'object' && k.nodeType ? k : {{ nodeType: 3, textContent: String(k), parentNode: null }};
        if (node.parentNode && node.parentNode.removeChild) node.parentNode.removeChild(node);
        node.parentNode = el;
        el.children.unshift(node);
        el.childNodes.unshift(node);
      }}
    }},
    insertBefore(newNode, refNode) {{
      if (!refNode) {{ el.append(newNode); return newNode; }}
      const idx = el.children.indexOf(refNode);
      if (idx < 0) {{ el.append(newNode); return newNode; }}
      if (newNode.parentNode && newNode.parentNode.removeChild) newNode.parentNode.removeChild(newNode);
      newNode.parentNode = el;
      el.children.splice(idx, 0, newNode);
      el.childNodes.splice(idx, 0, newNode);
      return newNode;
    }},
    removeChild(child) {{
      const i = el.children.indexOf(child);
      if (i >= 0) {{ el.children.splice(i, 1); el.childNodes.splice(i, 1); child.parentNode = null; }}
      return child;
    }},
    remove() {{ if (el.parentNode) el.parentNode.removeChild(el); }},
    setAttribute(k, v) {{
      attrs[k] = String(v);
      if (k.startsWith('data-')) {{
        const camel = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        dataset[camel] = String(v);
      }}
    }},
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
    getContext() {{ return (el._ctx = el._ctx || makeCanvasCtx()); }},
    querySelector(sel) {{ return el.querySelectorAll(sel)[0] || null; }},
    querySelectorAll(sel) {{
      const out = [];
      const walk = (n) => {{
        for (const c of (n.children || [])) {{
          if (c.nodeType === 1) {{
            if (matchesSel(c, sel)) out.push(c);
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

const doc = {{
  hidden: false,
  documentElement: makeEl('html'),
  body: makeEl('body'),
  createElement: (tag) => makeEl(tag),
  createTextNode: (t) => ({{ nodeType: 3, textContent: String(t), parentNode: null }}),
}};
doc.body.parentNode = doc.documentElement;
doc.documentElement.children.push(doc.body);

const storageMap = new Map();
const localStorage = {{
  getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
  setItem: (k, v) => storageMap.set(k, String(v)),
  removeItem: (k) => storageMap.delete(k),
}};

let rafSeq = 0;
const rafQueue = new Map();
const cancelledRafs = [];
let fakeNow = 1000;

const sandbox = {{
  window: null,
  document: doc,
  localStorage,
  performance: {{ now: () => fakeNow }},
  requestAnimationFrame: (cb) => {{
    const id = ++rafSeq;
    rafQueue.set(id, cb);
    return id;
  }},
  cancelAnimationFrame: (id) => {{
    cancelledRafs.push(id);
    rafQueue.delete(id);
  }},
  Math, Number, String, Array, Object, Set, Map, JSON, Date, console,
  HX: {{}},
}};
sandbox.window = sandbox;
sandbox.window.devicePixelRatio = 2;

function stepRaf(ms = 16.6) {{
  fakeNow += ms;
  const entries = Array.from(rafQueue.entries());
  rafQueue.clear();
  for (const [, cb] of entries) cb(fakeNow);
}}

vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(JS_PATH))}, 'utf8'), sandbox);

const HX = sandbox.window.HX;
{body}
"""
    res = subprocess.run(
        ["node", "-e", harness],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(15),
    )
    if res.returncode != 0:
        raise AssertionError(
            f"Node test failed (exit {res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return res.stdout


class TestHardwareCraftAndCrt(unittest.TestCase):
    def test_js_syntax_and_csp_compliance(self):
        chk = subprocess.run(["node", "--check", str(JS_PATH)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(chk.returncode, 0, f"node --check failed: {chk.stderr}")

        src = JS_PATH.read_text(encoding="utf-8")
        self.assertIn("'use strict';", src)
        self.assertIn("window.HX.crtMeters", src)
        self.assertNotIn("innerHTML", src, "Strict CSP violation: innerHTML found in crt_meters.js")
        self.assertNotRegex(src, r"\beval\s*\(", "Strict CSP violation: eval() found in crt_meters.js")
        self.assertNotRegex(src, r"\bnew\s+Function\b", "Strict CSP violation: new Function found in crt_meters.js")
        self.assertNotRegex(src, r"""['"]on[a-z]+\s*=""", "Inline event handler attribute found in crt_meters.js")

    def test_css_assets_scales_themes_and_scoping(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        required_assets = [
            "../assets/hw/panel-aluminum.webp",
            "../assets/hw/panel-silver.webp",
            "../assets/hw/cheek-walnut.webp",
            "../assets/hw/knob-cnc-dark.webp",
            "../assets/hw/knob-cnc-silver.webp",
            "../assets/hw/jack-35mm.webp",
            "../assets/hw/lamp-amber.webp",
        ]
        for asset in required_assets:
            self.assertIn(asset, css, f"Missing hardware WebP asset reference: {asset}")

        # Must preserve --ui-scale and --dev-scale without redefining them on :root
        self.assertIn("--dev-scale", css)
        self.assertIn("--ui-scale", css)
        self.assertNotRegex(css, r":root[^{]*\{[^}]*--ui-scale\s*:")
        self.assertNotRegex(css, r":root[^{]*\{[^}]*--dev-scale\s*:")

        # Must gate hardware craft rules under :root:not([data-hw-craft="0"])
        self.assertIn(':root:not([data-hw-craft="0"]) .dev.hx-hw-card', css)
        self.assertIn(':root:not([data-hw-craft="0"]) .dev .knob::before', css)
        self.assertIn(':root:not([data-hw-craft="0"]) .dev .knob::after', css)
        self.assertIn(':root:not([data-hw-craft="0"]) .dev:not(.off) .dev-t .led', css)
        self.assertIn(':root:not([data-hw-craft="0"]) .dev-sc-pill::before', css)
        self.assertIn(':root:not([data-hw-craft="0"]) .dev-lfo .dev-t::after', css)

        # Light themes and silver cards must map to silver faceplate + silver CNC knob
        for theme in ("light", "paper", "session-classic"):
            self.assertIn(f'[data-theme="{theme}"]', css)

        # Basic CSS brace balance check
        self.assertEqual(css.count("{"), css.count("}"), "Unbalanced curly braces in hardware_craft.css")

    def test_enable_disable_toggle_and_persistence(self):
        out = _run_node("""
const cm = HX.crtMeters;
if (cm.isEnabled() !== true) throw new Error('Expected default enabled=true');
if (doc.documentElement.dataset.hwCraft !== '1') throw new Error('Expected data-hw-craft=1 initially');

cm.setEnabled(false);
if (cm.isEnabled() !== false) throw new Error('Expected isEnabled() === false after setEnabled(false)');
if (doc.documentElement.dataset.hwCraft !== '0') throw new Error('Expected data-hw-craft=0');
if (localStorage.getItem('hx.hwCraft') !== '0') throw new Error('Expected hx.hwCraft=0 in localStorage');

cm.setEnabled(true);
if (cm.isEnabled() !== true) throw new Error('Expected isEnabled() === true after setEnabled(true)');
if (doc.documentElement.dataset.hwCraft !== '1') throw new Error('Expected data-hw-craft=1');
if (localStorage.getItem('hx.hwCraft') !== '1') throw new Error('Expected hx.hwCraft=1 in localStorage');
console.log('OK');
""")
        self.assertIn("OK", out)

    def test_mount_modes_drawing_shared_raf_and_destroy(self):
        out = _run_node("""
const cm = HX.crtMeters;
const host = makeEl('div');
doc.body.append(host);

const track = { id: 'tr1', name: 'Lead Synth', mute: false, meter: { l: -10, r: -12, pk: -6, clip: false } };
const device = { id: 'd1', name: 'Analog Synth', kind: 'synth', on: true, params: [{ n: 'Drive', v: 0.7, min: 0, max: 1 }], outs: [{ n: 'Out', v: -8, unit: 'dB' }] };

const w1 = cm.mount(host, track, device, { variant: 'compact' });
if (!w1 || !w1.el || !w1.canvas) throw new Error('mount() did not return widget handle');
if (cm.activeCount() !== 1) throw new Error('Expected activeCount=1, got ' + cm.activeCount());
if (!w1.el.classList.contains('hx-crt-widget') || !w1.el.classList.contains('hx-crt-compact')) {
  throw new Error('Missing compact widget classes');
}
if (!w1.el.querySelector('.hx-crt-bezel') || !w1.el.querySelector('.hx-crt-glass')) {
  throw new Error('Missing bezel or glass overlay');
}
const modeBtn = w1.el.querySelector('.hx-crt-mode');
if (!modeBtn || modeBtn.textContent !== 'SCOPE') throw new Error('Expected initial mode pill SCOPE');
if (w1.mode !== 'scope') throw new Error('Expected initial mode=scope');

// Mount a second widget and verify single shared rAF loop
const host2 = makeEl('div');
doc.body.append(host2);
const w2 = cm.mount(host2, track, device, { variant: 'wide' });
if (cm.activeCount() !== 2) throw new Error('Expected activeCount=2');
if (rafQueue.size !== 1) throw new Error('Expected single shared rAF handle, got ' + rafQueue.size);
if (!w2.el.classList.contains('hx-crt-wide')) throw new Error('Expected hx-crt-wide class');

// Cycle mode via click: scope -> fft -> vu -> scope
modeBtn.click();
if (w1.mode !== 'fft' || modeBtn.textContent !== 'FFT') throw new Error('Expected fft after first click');
modeBtn.click();
if (w1.mode !== 'vu' || modeBtn.textContent !== 'VU') throw new Error('Expected vu after second click');
modeBtn.click();
if (w1.mode !== 'scope' || modeBtn.textContent !== 'SCOPE') throw new Error('Expected scope after third click');

// Test active playback, clip, HX.meters, and NaN/Infinity stress values
HX.T = { playing: true };
HX.meters = { tr1: { l: 0.5, r: -1, pk: 0.8, clip: true } };
w1.setMode('vu');
stepRaf(16.6);
w1.setMode('fft');
stepRaf(16.6);
w1.setMode('scope');
stepRaf(16.6);

// Stress test NaN inputs
track.meter = { l: NaN, r: Infinity, pk: -Infinity };
device.params = [{ n: 'Broken', v: NaN, min: NaN, max: NaN }];
device.outs = [{ n: 'Out', v: NaN, unit: 'dB' }];
w1.sync();
w1.setMode('fft');
w1.sync();
w1.setMode('vu');
w1.sync();

// Skips disconnected or zero-width widgets without throwing or dropping activeCount
const beforeOps = w2.canvas._ctx.ops.length;
w2.el.clientWidth = 0;
stepRaf(16.6);
if (w2.canvas._ctx.ops.length !== beforeOps) throw new Error('Should skip widget with clientWidth === 0');
w2.el.clientWidth = 120;
host2.remove();
stepRaf(16.6);
if (w2.canvas._ctx.ops.length !== beforeOps) throw new Error('Should skip disconnected widget');
if (cm.activeCount() !== 2) throw new Error('Skipping should not prematurely destroy widgets');

// Destroy both and verify rAF stops cleanly
w1.destroy();
if (cm.activeCount() !== 1) throw new Error('Expected activeCount=1 after first destroy');
w2.destroy();
if (cm.activeCount() !== 0) throw new Error('Expected activeCount=0 after second destroy');
if (rafQueue.size !== 0) throw new Error('Expected shared rAF loop to stop when 0 widgets remain');
console.log('OK');
""")
        self.assertIn("OK", out)

    def test_decorate_card_variants_and_idempotency(self):
        out = _run_node("""
const cm = HX.crtMeters;

function makeDevCard(cat, opts = {}) {{
  const card = makeEl('div');
  card.classList.add('dev');
  card.setAttribute('data-cat', cat);
  if (opts.ext) card.classList.add('dev-ext');
  if (opts.drumRack) card.classList.add('drum-rack-dev');
  const title = makeEl('div');
  title.classList.add('dev-t');
  const body = makeEl('div');
  body.classList.add('dev-b');
  if (opts.svRoot) {{
    const sv = makeEl('div');
    sv.classList.add('sv-root');
    body.append(sv);
  }} else if (opts.ext) {{
    const extCard = makeEl('div');
    extCard.classList.add('dev-ext-card');
    body.append(extCard);
  }} else if (opts.drumRack) {{
    const dr = makeEl('div');
    dr.classList.add('drum-rack');
    body.append(dr);
  }} else {{
    const pg = makeEl('div');
    pg.classList.add('pgroup');
    body.append(pg);
  }}
  card.append(title, body);
  doc.body.append(card);
  return card;
}}

const track = { id: 'tr_a', name: 'Track A', meter: { l: -18, r: -16, pk: -12 } };

// 1. Synth / Instrument card -> wood + compact CRT prepended before .pgroup
const instCard = makeDevCard('inst');
const wInst = cm.decorateCard(instCard, track, { id: 'd_inst', name: 'Analog Synth', kind: 'synth', on: true, params: [] });
if (!instCard.classList.contains('hx-hw-card') || !instCard.classList.contains('hx-hw-wood')) {
  throw new Error('Instrument card missing hx-hw-card / hx-hw-wood');
}
if (!wInst || !wInst.el.classList.contains('hx-crt-compact')) throw new Error('Expected compact CRT on inst card');
const instBody = instCard.querySelector('.dev-b');
if (instBody.firstChild !== wInst.el) throw new Error('Compact CRT must be prepended before .pgroup');

// Idempotent second call must not duplicate
const countBefore = cm.activeCount();
const wInst2 = cm.decorateCard(instCard, track, { id: 'd_inst', name: 'Analog Synth', kind: 'synth', on: true, params: [] });
if (wInst2 !== wInst || cm.activeCount() !== countBefore || instBody.querySelectorAll('.hx-crt-widget').length !== 1) {
  throw new Error('decorateCard must be idempotent');
}

// 2. Saturator & Mod cards -> wood
const satCard = makeDevCard('sat');
cm.decorateCard(satCard, track, { id: 'd_sat', name: 'Tape Saturator', kind: 'sat', on: true, params: [] });
if (!satCard.classList.contains('hx-hw-wood')) throw new Error('Sat card missing hx-hw-wood');

// 3. EQ / Utility card -> silver + compact CRT
const eqCard = makeDevCard('eq');
cm.decorateCard(eqCard, track, { id: 'd_eq', name: 'Utility Trim', kind: 'eq', on: true, params: [] });
if (!eqCard.classList.contains('hx-hw-silver')) throw new Error('EQ card missing hx-hw-silver');

// 4. Space card -> plain faceplate + compact CRT (no wood, no silver)
const spCard = makeDevCard('space');
cm.decorateCard(spCard, track, { id: 'd_sp', name: 'Hall Reverb', kind: 'reverb', on: true, params: [] });
if (spCard.classList.contains('hx-hw-wood') || spCard.classList.contains('hx-hw-silver')) {
  throw new Error('Space card should not have wood or silver classes');
}

// 5. Card with existing .sv-root -> .hx-crt-styled + .hx-crt-strip inside .sv-root, NO .hx-crt-compact
const svCard = makeDevCard('dynamics', { svRoot: true });
const wSv = cm.decorateCard(svCard, track, { id: 'd_comp', name: 'Compressor', kind: 'comp', on: true, params: [] });
const svEl = svCard.querySelector('.sv-root');
if (!svEl.classList.contains('hx-crt-styled')) throw new Error('.sv-root missing .hx-crt-styled');
if (!wSv || !wSv.el.classList.contains('hx-crt-strip')) throw new Error('Expected .hx-crt-strip inside .sv-root');
if (svCard.querySelector('.hx-crt-compact')) throw new Error('Should not mount .hx-crt-compact on .sv-root card');

// 6. External plugin card (.dev-ext) and Drum Rack card -> faceplate only, no CRT widget
const extCard = makeDevCard('mod', { ext: true });
const wExt = cm.decorateCard(extCard, track, { id: 'd_ext', name: 'External VST', real: true, params: [] });
if (!extCard.classList.contains('hx-hw-card') || wExt !== null || extCard.querySelector('.hx-crt-widget')) {
  throw new Error('External card should not mount CRT widget');
}

const drCard = makeDevCard('inst', { drumRack: true });
const wDr = cm.decorateCard(drCard, track, { id: 'd_dr', name: 'Drum Rack', kind: 'drum_rack', params: [] });
if (!drCard.classList.contains('hx-hw-card') || wDr !== null || drCard.querySelector('.hx-crt-widget')) {
  throw new Error('Drum rack card should not mount CRT widget');
}

// Clean up all mounted widgets
for (const c of [instCard, satCard, eqCard, spCard, svCard]) {{
  if (c._hxCrtWidget) c._hxCrtWidget.destroy();
}}
if (cm.activeCount() !== 0) throw new Error('Expected activeCount=0 after cleanup');
console.log('OK');
""")
        self.assertIn("OK", out)

    def test_hx_h_integration_and_ballistics_decay(self):
        out = _run_node("""
const cm = HX.crtMeters;
HX.h = (sel, attrs, ...kids) => {
  const m = sel.match(/^([a-z0-9]+)?((?:[.#][\\w-]+)*)$/i);
  const el = doc.createElement((m && m[1]) || 'div');
  if (m && m[2]) m[2].replace(/([.#])([\\w-]+)/g, (_, t, n) => { if (t === '.') el.classList.add(n); else el.id = n; });
  if (attrs) for (const k in attrs) {
    const v = attrs[k];
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'text') el.textContent = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) el.append(k.nodeType ? k : doc.createTextNode(k));
  return el;
};

const host = makeEl('div');
doc.body.append(host);

// Demo / WebAudio playback with no track.meter yet
HX.T = { playing: true };
const trackNoMeter = { id: 'tr_demo', name: 'Demo Track', mute: false };
const dev = { id: 'd_demo', name: 'Demo Synth', kind: 'synth', on: true, params: [{ n: 'Cutoff', v: 0.8, min: 0, max: 1 }] };
const w = cm.mount(host, trackNoMeter, dev, { mode: 'vu' });
stepRaf(16.6);
if (!w.canvas._ctx.ops.includes('fillRect')) throw new Error('Expected VU bars drawn during demo playback');

// Clip + peak hold followed by silence decay
const mTrack = { id: 'tr_clip', name: 'Hot Track', mute: false, meter: { l: 0.4, r: 0.2, pk: 0.6, clip: true } };
const w2 = cm.mount(host, mTrack, dev, { mode: 'vu' });
stepRaf(16.6);
mTrack.meter = { l: -90, r: -90, pk: -90, clip: false };
for (let i = 0; i < 40; i++) stepRaf(50);

w.destroy();
w2.destroy();
if (cm.activeCount() !== 0) throw new Error('Expected activeCount=0');
console.log('OK');
""")
        self.assertIn("OK", out)


if __name__ == "__main__":
    unittest.main()
