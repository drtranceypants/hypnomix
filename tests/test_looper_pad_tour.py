"""Tests for the first-time Pad-Controller Looper Guided Tour popup & step flow."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
JS_PATH = ROOT / "hypnomix" / "app" / "daw" / "js" / "controller_companion.js"
CSS_PATH = ROOT / "hypnomix" / "app" / "daw" / "css" / "controller_companion.css"
LOOPER_VIEW_PATH = ROOT / "hypnomix" / "app" / "daw" / "js" / "looper_view.js"
NODE = shutil.which("node")


def _run_node(script: str) -> dict:
    harness = f"""
const fs = require('fs');
const vm = require('vm');

function makeClassList() {{
  const s = new Set();
  return {{
    add(...xs) {{ xs.forEach(x => s.add(x)); }},
    remove(...xs) {{ xs.forEach(x => s.delete(x)); }},
    toggle(x, f) {{ if (f === undefined) {{ if (s.has(x)) s.delete(x); else s.add(x); }} else if (f) s.add(x); else s.delete(x); }},
    contains(x) {{ return s.has(x); }},
    toString() {{ return Array.from(s).join(' '); }},
  }};
}}

function makeEl(tag) {{
  const attrs = {{}};
  const listeners = {{}};
  const node = {{
    tagName: String(tag || 'div').toUpperCase(),
    nodeType: 1,
    children: [],
    parentNode: null,
    style: {{ setProperty() {{}} }},
    dataset: {{}},
    classList: makeClassList(),
    textContent: '',
    value: '',
    hidden: false,
    disabled: false,
    setAttribute(k, v) {{ attrs[k] = String(v); if (k === 'class') String(v).split(/\\s+/).filter(Boolean).forEach(c => this.classList.add(c)); }},
    getAttribute(k) {{ return k in attrs ? attrs[k] : null; }},
    removeAttribute(k) {{ delete attrs[k]; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{ if (listeners[ev]) listeners[ev] = listeners[ev].filter(x => x !== fn); }},
    dispatchEvent(e) {{ (listeners[e.type] || []).forEach(fn => fn(e)); }},
    click() {{ this.dispatchEvent({{ type: 'click', preventDefault() {{}}, stopPropagation() {{}} }}); }},
    append(...kids) {{ kids.forEach(k => this.appendChild(k)); }},
    appendChild(k) {{
      if (!k) return k;
      if (typeof k === 'string') {{ this.textContent += k; return k; }}
      if (k.parentNode && k.parentNode.removeChild) k.parentNode.removeChild(k);
      k.parentNode = this;
      this.children.push(k);
      return k;
    }},
    removeChild(k) {{
      const i = this.children.indexOf(k);
      if (i >= 0) this.children.splice(i, 1);
      if (k) k.parentNode = null;
      return k;
    }},
    replaceChildren(...kids) {{ this.children = []; this.append(...kids); }},
    querySelectorAll(sel) {{
      const parts = sel.split(',').map(s => s.trim()).filter(Boolean);
      const out = [];
      const matches = (el, p) => {{
        if (p.startsWith('.')) return el.classList.contains(p.slice(1));
        const m = p.match(/^\\[([^=\\]]+)(?:=["']?([^"'\\]]+)["']?)?\\]$/);
        if (m) return m[2] !== undefined ? el.getAttribute(m[1]) === m[2] : el.getAttribute(m[1]) !== null;
        return el.tagName.toLowerCase() === p.toLowerCase();
      }};
      const walk = (el) => {{
        for (const ch of el.children) {{
          if (parts.some(p => matches(ch, p))) out.push(ch);
          walk(ch);
        }}
      }};
      walk(this);
      return out;
    }},
    querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: 100, height: 40, right: 100, bottom: 40 }}; }},
    focus() {{}},
    blur() {{}},
    get firstChild() {{ return this.children[0] || null; }},
    set className(v) {{ String(v || '').split(/\\s+/).filter(Boolean).forEach(c => this.classList.add(c)); }},
    get className() {{ return this.classList.toString(); }},
  }};
  return node;
}}

const store = {{}};
const body = makeEl('body');
const docListeners = {{}};
const document = {{
  body,
  hidden: false,
  createElement: makeEl,
  createElementNS: (_, t) => makeEl(t),
  createTextNode: (t) => ({{ nodeType: 3, textContent: String(t) }}),
  getElementById: () => null,
  querySelector: (s) => body.querySelector(s),
  querySelectorAll: (s) => body.querySelectorAll(s),
  addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
  removeEventListener: (ev, fn) => {{ if (docListeners[ev]) docListeners[ev] = docListeners[ev].filter(x => x !== fn); }},
}};

const sandbox = {{
  window: null,
  document,
  localStorage: {{
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => {{ store[k] = String(v); }},
    removeItem: (k) => {{ delete store[k]; }},
  }},
  navigator: {{}},
  fetch: () => Promise.resolve({{ ok: false, json: () => Promise.resolve({{}}) }}),
  EventSource: undefined,
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {{}},
  setInterval: () => 1,
  clearInterval: () => {{}},
  setTimeout: () => 1,
  clearTimeout: () => {{}},
  performance: {{ now: () => 0 }},
  Math, Number, String, Array, Object, Date, Set, Map, RegExp, JSON, Promise, console,
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;

vm.runInNewContext(fs.readFileSync({json.dumps(str(JS_PATH))}, 'utf8'), sandbox);

const res = vm.runInNewContext(`(() => {{
{script}
}})()`, sandbox);
process.stdout.write(JSON.stringify(res));
"""
    p = subprocess.run([NODE, "-e", harness], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
    return json.loads(p.stdout)


class TestLooperPadTour(unittest.TestCase):
    def test_css_and_looper_view_hooks_present(self):
        css = CSS_PATH.read_text(encoding="utf-8")
        self.assertIn(".cc-tour-layer", css)
        self.assertIn(".cc-tour-card", css)
        self.assertIn(".cc-tour-highlight", css)
        lv = LOOPER_VIEW_PATH.read_text(encoding="utf-8")
        self.assertIn("maybePromptLooperTour", lv)

    @unittest.skipUnless(NODE, "node required")
    def test_no_popup_when_no_pad_controller_or_knob_only_connected(self):
        out = _run_node("""
const cc = window.HX.controllerCompanion;
const promptedNone = cc.maybePromptLooperTour();
// Connect a knob-only controller (no pads) -> should NOT prompt
cc.syncStatus({ controllers: [{ name: 'Korg nanoKONTROL2', connected: true, kind: 'external' }] });
const detectedKnobOnly = cc.detectConnectedPadController();
const promptedKnobOnly = cc.maybePromptLooperTour();
return { promptedNone, detectedKnobOnly, promptedKnobOnly };
""")
        self.assertFalse(out["promptedNone"])
        self.assertIsNone(out["detectedKnobOnly"])
        self.assertFalse(out["promptedKnobOnly"])

    @unittest.skipUnless(NODE, "node required")
    def test_first_time_push3_prompt_interactive_steps_and_persistence(self):
        out = _run_node("""
const cc = window.HX.controllerCompanion;
cc.syncStatus({
  display: { connected: true, model: 'Ableton Push 3', measured_fps: 60 },
  midi: { connected: true, input: 'Ableton Push 3 Live Port' },
});
const prompted = cc.maybePromptLooperTour();
const stPrompt = cc.getLooperTourState();
const dialog = document.querySelector('[data-looper-tour-phase="prompt"]');
const promptTitle = dialog ? dialog.querySelector('.cc-tour-title').textContent : '';

// Click Start Guided Tour -> Step 1 of 5
dialog.querySelector('[data-looper-tour-start]').click();
const step1State = cc.getLooperTourState();
const step1Title = document.querySelector('.cc-tour-title').textContent;
const step1Body = document.querySelector('.cc-tour-body').textContent;

// Advance through all 5 steps -> Done closes and marks seen
for (let i = 0; i < 5; i++) {
  document.querySelector('[data-looper-tour-next]').click();
}
const afterDone = cc.getLooperTourState();
const promptedSecondTime = cc.maybePromptLooperTour();

// Connecting a DIFFERENT pad controller (Akai LPD8) triggers a fresh controller-specific prompt!
cc.syncStatus({
  display: { connected: false, model: '' },
  midi: { connected: false },
  controllers: [{ name: 'Akai LPD8', connected: true, kind: 'external' }],
});
const promptedLpd8 = cc.maybePromptLooperTour();
const lpd8Title = document.querySelector('.cc-tour-title').textContent;
document.querySelector('[data-looper-tour-dismiss]').click();
const promptedLpd8Again = cc.maybePromptLooperTour();

return {
  prompted,
  stPrompt,
  promptTitle,
  step1State,
  step1Title,
  step1Body,
  afterDone,
  promptedSecondTime,
  promptedLpd8,
  lpd8Title,
  promptedLpd8Again,
};
""")
        self.assertTrue(out["prompted"])
        self.assertEqual(out["stPrompt"]["phase"], "prompt")
        self.assertIn("Ableton Push 3", out["promptTitle"])
        self.assertEqual(out["step1State"]["phase"], "steps")
        self.assertEqual(out["step1State"]["stepIdx"], 0)
        self.assertIn("Row 8", out["step1Title"])
        self.assertIn("Push 3", out["step1Body"])
        self.assertFalse(out["afterDone"]["open"])
        self.assertFalse(out["promptedSecondTime"])
        self.assertTrue(out["promptedLpd8"])
        self.assertIn("Akai LPD8", out["lpd8Title"])
        self.assertFalse(out["promptedLpd8Again"])


if __name__ == "__main__":
    unittest.main()
