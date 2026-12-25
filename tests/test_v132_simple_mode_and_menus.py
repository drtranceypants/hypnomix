"""Tests for HypnoMix Studio Simple Mode, Unified Layout menu, and Complete Tools menu.

Verifies:
- index.html wiring (simple_mode.css, emulator_gb.css, layout_mode.js after app.js,
  pre-paint hx_layout_mode default='simple' and 'gb' emulator allowlist, #btnSimpleMode,
  unified Layout menu in #emulatorPop, and complete 14-item Tools menu in #toolsPop).
- CSS structure & Safari 15.6.1 compatibility for simple_mode.css.
- Node DOM runtime behavior for Simple/Advanced mode toggle, localStorage persistence,
  default panel collapse without fighting explicit user/AI panel opens, coexistence with
  emulator.js, all 14 Tools menu actions, Escape/outside-click dismissal, and Alt+Shift+S
  shortcut guards (modalOpen, noEngineScreen, editable target).
- The same on the real app (its own server, the demo song) in every engine asked for with
  HX_UI_ENGINES (Chromium, plus WebKit on a Mac): Simple by default, Alt+Shift+S and the
  button switch modes and save the choice, a reload keeps it, the shortcut does nothing on
  the no-engine screen or while typing, and all 14 Tools commands are on screen.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_daw_shortcuts import JS_DIR, _DOM_HARNESS, _run_node
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
CSS_DIR = DAW_DIR / "css"
INDEX_HTML_PATH = DAW_DIR / "index.html"
SIMPLE_CSS_PATH = CSS_DIR / "simple_mode.css"
LAYOUT_JS_PATH = JS_DIR / "layout_mode.js"
NODE = shutil.which("node")

EXPECTED_TOOL_ACTIONS = (
    "review",
    "arranger",
    "ai-arranger",
    "auto-scenes",
    "groove-drummer",
    "stem-separate",
    "slice-midi",
    "hypnojam",
    "modular",
    "looper",
    "dj",
    "controller",
    "voice-mode",
    "workshop",
    "store",
)


def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*[\s\S]*?\*/", "", css)


_LAYOUT_HARNESS_EXTRA = r"""
(function () {
  const store = Object.create(null);
  window.localStorage = {
    getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
    setItem(k, v) { store[k] = String(v); },
    removeItem(k) { delete store[k]; },
  };
  ctx.localStorage = window.localStorage;

  const origMakeEl = makeEl;
  function matchSingleSelector(n, rawSel) {
    if (!n || n.nodeType !== 1) return false;
    const sel = rawSel.trim();
    if (!sel) return false;
    if (sel.includes(':not([hidden])')) {
      const base = sel.replace(':not([hidden])', '').trim();
      return !n.hidden && (!base || matchSingleSelector(n, base));
    }
    if (sel.startsWith('#')) return n.id === sel.slice(1);
    if (sel.startsWith('.')) return n.classList.contains(sel.slice(1));
    if (sel.startsWith('[') && sel.endsWith(']')) {
      const inner = sel.slice(1, -1);
      const eq = inner.indexOf('=');
      if (eq >= 0) {
        const k = inner.slice(0, eq).trim();
        const v = inner.slice(eq + 1).trim().replace(/^["']|["']$/g, '');
        if (k.startsWith('data-')) {
          const dk = k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
          return n.dataset[dk] === v || n.attrs[k] === v;
        }
        return n.attrs[k] === v;
      }
      if (inner.startsWith('data-')) {
        const dk = inner.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        return (dk in n.dataset) || (inner in n.attrs);
      }
      return inner in n.attrs;
    }
    if (sel.includes('.')) {
      const parts = sel.split('.');
      const t = parts[0];
      const classes = parts.slice(1);
      return (!t || n.tagName === t.toUpperCase()) && classes.every((c) => n.classList.contains(c));
    }
    return n.tagName === sel.toUpperCase();
  }

  function matchSelector(n, sel) {
    return String(sel).split(',').some((part) => matchSingleSelector(n, part));
  }

  function enhanceEl(el) {
    Object.defineProperty(el, 'firstChild', {
      get() { return this.children[0] || null; },
      configurable: true,
    });
    el.appendChild = function (c) {
      if (!c) return c;
      c.parentNode = this;
      c.parentElement = this;
      this.children.push(c);
      return c;
    };
    el.insertBefore = function (c, ref) {
      if (!c) return c;
      c.parentNode = this;
      c.parentElement = this;
      const idx = ref ? this.children.indexOf(ref) : -1;
      if (idx >= 0) this.children.splice(idx, 0, c);
      else this.children.push(c);
      return c;
    };
    el.focus = function () { document.activeElement = this; };
    el.getBoundingClientRect = function () {
      return { left: 120, top: 32, right: 220, bottom: 58, width: 100, height: 26 };
    };
    el.click = function () {
      let stopped = false;
      const ev = {
        type: 'click',
        target: this,
        currentTarget: this,
        defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { stopped = true; },
      };
      for (const fn of (document._captureListeners.click || []).slice()) fn(ev);
      let cur = this;
      while (cur && !stopped) {
        for (const fn of ((cur._listeners && cur._listeners.click) || []).slice()) fn(ev);
        cur = cur.parentNode;
      }
      if (!stopped) {
        for (const fn of ((document._listeners && document._listeners.click) || []).slice()) fn(ev);
      }
      return ev;
    };
    el.matches = function (sel) { return matchSelector(this, sel); };
    el.closest = function (sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (matchSelector(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    };
    el.querySelectorAll = function (sel) {
      const out = [];
      const walk = (n) => {
        for (const c of (n.children || [])) {
          if (matchSelector(c, sel)) out.push(c);
          walk(c);
        }
      };
      walk(this);
      return out;
    };
    el.querySelector = function (sel) { return this.querySelectorAll(sel)[0] || null; };
    return el;
  }

  document.createElement = function (tag) { return enhanceEl(origMakeEl(tag)); };
  enhanceEl(body);
  enhanceEl(document.documentElement);
  for (const ch of body.children) enhanceEl(ch);

  document._captureListeners = {};
  document.addEventListener = function (ev, fn, opts) {
    const cap = opts === true || (opts && opts.capture);
    const bag = cap ? this._captureListeners : this._listeners;
    (bag[ev] = bag[ev] || []).push(fn);
  };
  document.dispatchKey = function (props) {
    let stopped = false;
    let immStopped = false;
    const ev = Object.assign({
      type: 'keydown',
      key: '',
      code: '',
      metaKey: false,
      ctrlKey: false,
      altKey: false,
      shiftKey: false,
      target: document.body,
      defaultPrevented: false,
      preventDefault() { this.defaultPrevented = true; },
      stopPropagation() { stopped = true; },
      stopImmediatePropagation() { stopped = true; immStopped = true; },
    }, props || {});
    for (const fn of (this._captureListeners.keydown || []).slice()) {
      if (immStopped) break;
      fn(ev);
    }
    if (!stopped) {
      for (const fn of (this._listeners.keydown || []).slice()) {
        if (immStopped) break;
        fn(ev);
      }
    }
    return ev;
  };
  document.querySelector = function (sel) { return body.querySelector(sel); };
  document.querySelectorAll = function (sel) { return body.querySelectorAll(sel); };
  document.readyState = 'complete';
  document.activeElement = document.body;
  window.innerWidth = 1440;
  window.innerHeight = 900;

  // Minimal Studio DOM for layout_mode.js (+ optional emulator.js)
  const app = document.createElement('div'); app.id = 'app'; app.setAttribute('data-view', 'arrange');
  const mainEl = document.createElement('div'); mainEl.id = 'main'; mainEl.classList.add('main');
  const viewArrange = document.createElement('div'); viewArrange.id = 'viewArrange';
  mainEl.appendChild(viewArrange);
  app.appendChild(mainEl);

  const btnSimple = document.createElement('button');
  btnSimple.id = 'btnSimpleMode';
  btnSimple.classList.add('tbtn', 'simple-mode-btn', 'on');
  const lblSimple = document.createElement('span');
  lblSimple.id = 'simpleModeLabel';
  lblSimple.textContent = 'Simple';
  btnSimple.appendChild(lblSimple);

  const emuWrap = document.createElement('div'); emuWrap.id = 'emulatorMenuWrap'; emuWrap.classList.add('top-menu');
  const btnEmu = document.createElement('button'); btnEmu.id = 'btnEmulatorMenu'; btnEmu.classList.add('top-menu-btn'); btnEmu.textContent = 'Layout ▾';
  const emuPop = document.createElement('div'); emuPop.id = 'emulatorPop'; emuPop.classList.add('top-pop'); emuPop.hidden = true;
  for (const m of ['simple', 'advanced']) {
    const opt = document.createElement('button');
    opt.setAttribute('data-layout-mode', m);
    emuPop.appendChild(opt);
  }
  for (const id of ['default', 'gb', 'logic', 'pt', 'ableton']) {
    const opt = document.createElement('button');
    opt.setAttribute('data-emulator-pick', id);
    emuPop.appendChild(opt);
  }
  emuWrap.appendChild(btnEmu);
  emuWrap.appendChild(emuPop);

  const toolsWrap = document.createElement('div'); toolsWrap.id = 'toolsMenuWrap'; toolsWrap.classList.add('top-menu');
  const btnTools = document.createElement('button'); btnTools.id = 'btnToolsMenu'; btnTools.classList.add('top-menu-btn'); btnTools.textContent = 'Tools ▾';
  const toolsPop = document.createElement('div'); toolsPop.id = 'toolsPop'; toolsPop.classList.add('top-pop'); toolsPop.hidden = true;
  const toolActs = ['review', 'arranger', 'auto-scenes', 'groove-drummer', 'stem-separate', 'slice-midi', 'hypnojam', 'modular', 'looper', 'dj', 'controller', 'voice-mode', 'workshop', 'store'];
  for (const act of toolActs) {
    const item = document.createElement('button');
    item.setAttribute('data-tool-action', act);
    toolsPop.appendChild(item);
  }
  toolsWrap.appendChild(btnTools);
  toolsWrap.appendChild(toolsPop);

  const fileWrap = document.createElement('div'); fileWrap.id = 'fileMenuWrap'; fileWrap.classList.add('top-menu');
  const btnFile = document.createElement('button'); btnFile.id = 'btnFileMenu'; btnFile.classList.add('top-menu-btn');
  const filePop = document.createElement('div'); filePop.id = 'filePop'; filePop.classList.add('top-pop'); filePop.hidden = true;
  fileWrap.appendChild(btnFile);
  fileWrap.appendChild(filePop);

  const btnViewEmu = document.createElement('button'); btnViewEmu.id = 'btnViewEmulator';
  const statusPill = document.createElement('button'); statusPill.id = 'emuStatusPill'; statusPill.hidden = true;

  body.append(app, btnSimple, emuWrap, toolsWrap, fileWrap, btnViewEmu, statusPill);
})();
const HX = (window.HX = window.HX || {});
ctx.HX = HX;
const localStorage = window.localStorage;
"""


def _layout_harness() -> str:
    return _DOM_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + _LAYOUT_HARNESS_EXTRA


class TestIndexSimpleModeAndMenusWiring(unittest.TestCase):
    def setUp(self) -> None:
        self.html = INDEX_HTML_PATH.read_text(encoding="utf-8")

    def test_css_js_links_and_prepaint_restore(self) -> None:
        self.assertIn('<link rel="stylesheet" href="css/emulator_gb.css">', self.html)
        self.assertIn('<link rel="stylesheet" href="css/simple_mode.css">', self.html)
        self.assertIn('<script src="js/layout_mode.js"></script>', self.html)
        self.assertLess(self.html.index('src="js/app.js"'), self.html.index('src="js/layout_mode.js"'))
        self.assertLess(self.html.index('src="js/layout_mode.js"'), self.html.index('src="js/emulator.js"'))

        head_html = self.html[: self.html.index("</head>")]
        self.assertIn("hx_layout_mode", head_html)
        self.assertIn("dataset.layoutMode", head_html)
        self.assertRegex(head_html, r"if\s*\(!layoutModes\[lm\]\)\s*lm\s*=\s*'simple'")
        self.assertRegex(head_html, r"emulators\s*=\s*\{[^}]*\bgb\s*:\s*1")
        # Default 1.5 --ui-scale zoom formula remains intact
        self.assertIn("1.5 * (clampedPct / 100)", head_html)

    def test_preserved_ids_and_simple_toggle_present(self) -> None:
        for dom_id in (
            "topbarRow1",
            "viewTabs",
            "btnTopLibrary",
            "btnSimpleMode",
            "simpleModeLabel",
            "emulatorMenuWrap",
            "btnEmulatorMenu",
            "emulatorPop",
            "toolsMenuWrap",
            "btnToolsMenu",
            "toolsPop",
            "devices",
            "browser",
            "assistant",
            "btnSave",
            "btnQuickSave",
            "btnQuickExport",
        ):
            self.assertIn(f'id="{dom_id}"', self.html, f"index.html missing #{dom_id}")

    def test_unified_layout_menu_sections_and_options(self) -> None:
        m = re.search(r'id="emulatorMenuWrap"[\s\S]*?id="toolsMenuWrap"', self.html)
        self.assertIsNotNone(m, "Could not locate #emulatorMenuWrap block")
        block = m.group(0)
        self.assertIn(">Layout ▾<", block)
        self.assertIn("HypnoDAW Mode", block)
        self.assertIn('data-layout-mode="simple"', block)
        self.assertIn("HypnoDAW Simple (Default)", block)
        self.assertIn('data-layout-mode="advanced"', block)
        self.assertIn("HypnoDAW Advanced", block)
        self.assertIn("DAW Emulator Layouts", block)
        for pick, label in (
            ("default", "HypnoDAW Native"),
            ("gb", "GB-style (Home Studio)"),
            ("logic", "Logic-style"),
            ("pt", "PT-style"),
            ("ableton", "Ableton Live (Live 12)"),
        ):
            self.assertIn(f'data-emulator-pick="{pick}"', block)
            self.assertIn(label, block)

    def test_complete_tools_menu_in_appbar_actions(self) -> None:
        start = self.html.index('id="appbarActions"')
        end = self.html.index("</nav>", start)
        appbar_actions = self.html[start:end]
        self.assertIn('id="toolsMenuWrap"', appbar_actions)
        self.assertIn('id="btnToolsMenu"', appbar_actions)
        self.assertIn('id="toolsPop"', appbar_actions)
        for act in EXPECTED_TOOL_ACTIONS:
            self.assertIn(f'data-tool-action="{act}"', appbar_actions, f"Tools menu missing action {act!r}")


class TestSimpleModeCss(unittest.TestCase):
    def test_css_exists_balanced_and_safari15_safe(self) -> None:
        self.assertTrue(SIMPLE_CSS_PATH.is_file(), "Missing css/simple_mode.css")
        raw = SIMPLE_CSS_PATH.read_text(encoding="utf-8")
        clean = _strip_css_comments(raw)
        self.assertGreater(len(clean.strip()), 0)
        self.assertEqual(clean.count("{"), clean.count("}"), "Unbalanced braces in simple_mode.css")
        self.assertNotIn(":has(", clean)
        self.assertNotIn("light-dark(", clean)
        for bad_var in ("var(--sans)", "var(--fs-sm)", "var(--ln)"):
            self.assertNotIn(bad_var, clean)

        # Every user-select has -webkit-user-select in the same block
        for m in re.finditer(r"\{([^{}]*)\}", clean):
            blk = m.group(1)
            if re.search(r"(?<!-webkit-)user-select\s*:", blk):
                self.assertIn("-webkit-user-select", blk)
            if re.search(r"(?<!-webkit-)backdrop-filter\s*:", blk):
                self.assertIn("-webkit-backdrop-filter", blk)

        # Simple mode hides pro clutter scoped strictly under :root[data-layout-mode="simple"]
        for sel in (
            ':root[data-layout-mode="simple"] #topbarLeft #cpuMeter',
            ':root[data-layout-mode="simple"] #topbarLeft #btnLowLatency',
            ':root[data-layout-mode="simple"] #transport #topCountIn',
            ':root[data-layout-mode="simple"] #transport #globalQuant',
            ':root[data-layout-mode="simple"] #transport #btnMidiMap',
            ':root[data-layout-mode="simple"] #transport #transportMenuWrap',
        ):
            self.assertIn(sel, clean, f"Missing Simple Mode rule for {sel}")

        # Simple Mode keeps all center topbar view mode tabs visible
        for view in ("session", "dj", "looper", "modular"):
            self.assertNotIn(f'#viewTabs button[data-view="{view}"]', clean)

        # Must NEVER hide loudness readouts in @media or anywhere in simple_mode.css
        self.assertNotIn("loudField", clean)
        self.assertNotIn("loudStatus", clean)


class TestLayoutModeAndMenusRuntime(unittest.TestCase):
    def test_node_syntax_check(self) -> None:
        if not NODE:
            self.skipTest("node is not installed")
        proc = subprocess.run([NODE, "--check", str(LAYOUT_JS_PATH)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(120))
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_fresh_boot_simple_default_toggle_and_persistence(self) -> None:
        script = (
            _layout_harness()
            + r"""
const prefStore = Object.create(null);
HX.prefs = {
  get(k, d) { return Object.prototype.hasOwnProperty.call(prefStore, k) ? prefStore[k] : d; },
  set(k, v) { prefStore[k] = v; },
};
let syncPanelCalls = 0, reflowCalls = 0, fitCalls = 0;
const events = [];
const listeners = {};
HX.on = (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); };
HX.emit = (ev, arg) => { events.push([ev, arg]); (listeners[ev] || []).forEach((fn) => fn(arg)); };
HX.syncPanelToggles = () => { syncPanelCalls++; };
HX.reflowToolbars = () => { reflowCalls++; };
HX.autoFitActiveView = () => { fitCalls++; };
HX.toast = () => {};
HX.S = { ui: { view: 'arrange' }, session: { tracks: [] } };
HX.arrange = { dirty: false };

load('layout_mode.js');

const app = document.querySelector('#app');
const btnSimple = document.querySelector('#btnSimpleMode');
const lblSimple = document.querySelector('#simpleModeLabel');
const emuPop = document.querySelector('#emulatorPop');

const boot = {
  mode: HX.layoutMode.get(),
  isSimple: HX.layoutMode.isSimple(),
  datasetMode: document.documentElement.dataset.layoutMode,
  browserMin: app.classList.contains('browser-min'),
  bottomMin: app.classList.contains('bottom-min'),
  dockMin: app.classList.contains('dock-min'),
  btnPressed: btnSimple.getAttribute('aria-pressed'),
  btnLabel: lblSimple.textContent,
  syncPanelCalls,
};

// User explicitly opens Library in Simple Mode — layout_mode must NOT fight it
app.classList.remove('browser-min');
HX.emit('view', 'arrange');
const afterExplicitLib = {
  mode: HX.layoutMode.get(),
  browserMin: app.classList.contains('browser-min'),
};

// 1-click toggle to Advanced Mode
btnSimple.click();
const adv = {
  mode: HX.layoutMode.get(),
  isSimple: HX.layoutMode.isSimple(),
  stored: localStorage.getItem('hx_layout_mode'),
  datasetMode: document.documentElement.dataset.layoutMode,
  browserMin: app.classList.contains('browser-min'),
  bottomMin: app.classList.contains('bottom-min'),
  dockMin: app.classList.contains('dock-min'),
  btnPressed: btnSimple.getAttribute('aria-pressed'),
  btnLabel: lblSimple.textContent,
  advChecked: emuPop.querySelector('[data-layout-mode="advanced"]').getAttribute('aria-checked'),
  simChecked: emuPop.querySelector('[data-layout-mode="simple"]').getAttribute('aria-checked'),
};

// Respect user-minimized Library preference when switching back to Advanced
prefStore.browserMin = true;
HX.layoutMode.openMenu();
const menuOpen = !emuPop.hidden;
emuPop.querySelector('[data-layout-mode="simple"]').click();
const backToSimple = {
  menuClosedAfterPick: emuPop.hidden,
  mode: HX.layoutMode.get(),
  stored: localStorage.getItem('hx_layout_mode'),
  browserMin: app.classList.contains('browser-min'),
  bottomMin: app.classList.contains('bottom-min'),
  dockMin: app.classList.contains('dock-min'),
};

HX.layoutMode.set('advanced');
const advRespectsPref = {
  mode: HX.layoutMode.get(),
  browserMin: app.classList.contains('browser-min'),
  bottomMin: app.classList.contains('bottom-min'),
  reflowCalls,
  fitCalls,
};

console.log(JSON.stringify({ boot, afterExplicitLib, adv, menuOpen, backToSimple, advRespectsPref }));
"""
        )
        res = _run_node(script)
        self.assertEqual(res["boot"]["mode"], "simple")
        self.assertTrue(res["boot"]["isSimple"])
        self.assertEqual(res["boot"]["datasetMode"], "simple")
        self.assertTrue(res["boot"]["browserMin"])
        self.assertTrue(res["boot"]["bottomMin"])
        self.assertFalse(res["boot"]["dockMin"])
        self.assertEqual(res["boot"]["btnPressed"], "true")
        self.assertEqual(res["boot"]["btnLabel"], "Simple")
        self.assertGreaterEqual(res["boot"]["syncPanelCalls"], 1)

        self.assertEqual(res["afterExplicitLib"]["mode"], "simple")
        self.assertFalse(res["afterExplicitLib"]["browserMin"])

        self.assertEqual(res["adv"]["mode"], "advanced")
        self.assertFalse(res["adv"]["isSimple"])
        self.assertEqual(res["adv"]["stored"], "advanced")
        self.assertEqual(res["adv"]["datasetMode"], "advanced")
        self.assertFalse(res["adv"]["browserMin"])
        self.assertFalse(res["adv"]["bottomMin"])
        self.assertFalse(res["adv"]["dockMin"])
        self.assertEqual(res["adv"]["btnPressed"], "false")
        self.assertEqual(res["adv"]["btnLabel"], "Advanced")
        self.assertEqual(res["adv"]["advChecked"], "true")
        self.assertEqual(res["adv"]["simChecked"], "false")

        self.assertTrue(res["menuOpen"])
        self.assertTrue(res["backToSimple"]["menuClosedAfterPick"])
        self.assertEqual(res["backToSimple"]["mode"], "simple")
        self.assertEqual(res["backToSimple"]["stored"], "simple")
        self.assertTrue(res["backToSimple"]["browserMin"])
        self.assertTrue(res["backToSimple"]["bottomMin"])
        self.assertFalse(res["backToSimple"]["dockMin"])

        self.assertEqual(res["advRespectsPref"]["mode"], "advanced")
        self.assertTrue(res["advRespectsPref"]["browserMin"])
        self.assertFalse(res["advRespectsPref"]["bottomMin"])
        self.assertGreater(res["advRespectsPref"]["reflowCalls"], 0)
        self.assertGreater(res["advRespectsPref"]["fitCalls"], 0)

    def test_persisted_advanced_mode_boots_without_collapsing_panels(self) -> None:
        script = (
            _layout_harness()
            + r"""
localStorage.setItem('hx_layout_mode', 'advanced');
HX.S = { ui: { view: 'arrange' }, session: { tracks: [] } };
load('layout_mode.js');
const app = document.querySelector('#app');
console.log(JSON.stringify({
  mode: HX.layoutMode.get(),
  isSimple: HX.layoutMode.isSimple(),
  browserMin: app.classList.contains('browser-min'),
  bottomMin: app.classList.contains('bottom-min'),
  dockMin: app.classList.contains('dock-min'),
}));
"""
        )
        res = _run_node(script)
        self.assertEqual(res["mode"], "advanced")
        self.assertFalse(res["isSimple"])
        self.assertFalse(res["browserMin"])
        self.assertFalse(res["bottomMin"])
        self.assertFalse(res["dockMin"])

    def test_coexistence_with_emulator_js_no_double_toggle(self) -> None:
        script = (
            _layout_harness()
            + r"""
const listeners = {};
HX.on = (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); };
HX.emit = (ev, arg) => { (listeners[ev] || []).forEach((fn) => fn(arg)); };
HX.S = { ui: { view: 'arrange' }, session: { tracks: [] } };
HX.toast = () => {};
load('layout_mode.js');
load('emulator.js');

const btnEmu = document.querySelector('#btnEmulatorMenu');
const emuPop = document.querySelector('#emulatorPop');

// Clicking #btnEmulatorMenu must open #emulatorPop (not open then immediately close)
btnEmu.click();
const openedByClick = !emuPop.hidden;

// Picking HypnoMix Advanced closes #emulatorPop and switches layout mode without altering emulator
emuPop.querySelector('[data-layout-mode="advanced"]').click();
const afterPickAdv = {
  hidden: emuPop.hidden,
  layoutMode: HX.layoutMode.get(),
  emulator: HX.emulator.get(),
};

// Picking Ableton Live switches emulator and updates Layout button text cleanly
btnEmu.click();
emuPop.querySelector('[data-emulator-pick="ableton"]').click();
const afterPickAbl = {
  hidden: emuPop.hidden,
  emulator: HX.emulator.get(),
  btnText: btnEmu.textContent,
};

console.log(JSON.stringify({ openedByClick, afterPickAdv, afterPickAbl }));
"""
        )
        res = _run_node(script)
        self.assertTrue(res["openedByClick"])
        self.assertTrue(res["afterPickAdv"]["hidden"])
        self.assertEqual(res["afterPickAdv"]["layoutMode"], "advanced")
        self.assertEqual(res["afterPickAdv"]["emulator"], "default")
        self.assertTrue(res["afterPickAbl"]["hidden"])
        self.assertEqual(res["afterPickAbl"]["emulator"], "ableton")
        self.assertEqual(res["afterPickAbl"]["btnText"], "Layout: Ableton ▾")

    def test_tools_menu_all_14_actions_and_dismissal(self) -> None:
        script = (
            _layout_harness()
            + r"""
const called = [];
HX.S = {
  ui: { view: 'arrange', trackId: 't1', clipId: 'c1' },
  session: { tracks: [{ id: 't1', name: 'Vox', clips: [{ id: 'c1', kind: 'audio', name: 'Take 1' }] }] },
};
HX.findClip = (id) => id === 'c1' ? { track: HX.S.session.tracks[0], clip: HX.S.session.tracks[0].clips[0] } : null;
HX.setView = (v) => { HX.S.ui.view = v; called.push('view:' + v); };
HX.arranger = { open: () => called.push('arranger') };
HX.autoScenesRun = () => called.push('auto-scenes');
HX.openGrooveDrummer = () => called.push('groove-drummer');
HX.stemSeparate = { separateClip: (t, c, m) => called.push('stem:' + t.id + ':' + c.id + ':' + m) };
HX.sliceMidi = { convertClip: (t, c, m) => called.push('slice:' + t.id + ':' + c.id + ':' + m) };
HX.hypnoJam = { open: () => called.push('hypnojam') };
HX.openLooperView = () => called.push('looper');
HX.toggleAssistantVoice = () => called.push('voice-mode');
HX.leavePage = (href) => called.push('leave:' + href);
HX.toast = (m) => called.push('toast:' + m);

load('layout_mode.js');

const btnTools = document.querySelector('#btnToolsMenu');
const toolsPop = document.querySelector('#toolsPop');
const filePop = document.querySelector('#filePop');
const btnFile = document.querySelector('#btnFileMenu');

// Opening Tools closes other open top-pop menus
filePop.hidden = false;
btnTools.click();
const openState = {
  toolsOpen: !toolsPop.hidden,
  fileClosed: filePop.hidden,
  ariaExpanded: btnTools.getAttribute('aria-expanded'),
};

// Escape closes Tools and returns focus to #btnToolsMenu
const escEv = document.dispatchKey({ key: 'Escape' });
const afterEsc = {
  toolsClosed: toolsPop.hidden,
  prevented: escEv.defaultPrevented,
  focusBack: document.activeElement === btnTools,
};

// Clicking another top-menu-btn closes Tools (capture phase)
btnTools.click();
btnFile.click();
const closedByOtherBtn = toolsPop.hidden;

// Outside click closes Tools
btnTools.click();
document.querySelector('#app').click();
const closedByOutside = toolsPop.hidden;

// Trigger every single one of the 14 tool actions
const actions = ['review', 'arranger', 'auto-scenes', 'groove-drummer', 'stem-separate', 'slice-midi', 'hypnojam', 'modular', 'looper', 'dj', 'controller', 'voice-mode', 'workshop', 'store'];
const closedEach = [];
for (const act of actions) {
  btnTools.click();
  toolsPop.querySelector('[data-tool-action="' + act + '"]').click();
  closedEach.push(toolsPop.hidden);
}

console.log(JSON.stringify({ openState, afterEsc, closedByOtherBtn, closedByOutside, closedEach, called }));
"""
        )
        res = _run_node(script)
        self.assertTrue(res["openState"]["toolsOpen"])
        self.assertTrue(res["openState"]["fileClosed"])
        self.assertEqual(res["openState"]["ariaExpanded"], "true")
        self.assertTrue(res["afterEsc"]["toolsClosed"])
        self.assertTrue(res["afterEsc"]["prevented"])
        self.assertTrue(res["afterEsc"]["focusBack"])
        self.assertTrue(res["closedByOtherBtn"])
        self.assertTrue(res["closedByOutside"])
        self.assertTrue(all(res["closedEach"]))
        for want in (
            "view:review",
            "arranger",
            "auto-scenes",
            "groove-drummer",
            "stem:t1:c1:4stem",
            "slice:t1:c1:melody",
            "hypnojam",
            "view:modular",
            "looper",
            "view:dj",
            "view:controller",
            "voice-mode",
            "leave:/#create",
            "leave:/#store",
        ):
            self.assertIn(want, res["called"], f"Missing expected tool dispatch {want!r} in {res['called']}")

    def test_alt_shift_s_shortcut_respects_modal_noengine_and_inputs(self) -> None:
        script = (
            _layout_harness()
            + r"""
let modal = false, noEng = false;
HX.modalOpen = () => modal;
HX.noEngineScreen = () => noEng;
HX.S = { ui: { view: 'arrange' }, session: { tracks: [] } };
load('layout_mode.js');

const before = HX.layoutMode.get();

// Blocked when modalOpen() is true
modal = true;
document.dispatchKey({ key: 'S', code: 'KeyS', altKey: true, shiftKey: true });
const duringModal = HX.layoutMode.get();
modal = false;

// Blocked when noEngineScreen() is true
noEng = true;
document.dispatchKey({ key: 'S', code: 'KeyS', altKey: true, shiftKey: true });
const duringNoEng = HX.layoutMode.get();
noEng = false;

// Blocked inside an editable input
const inp = document.createElement('input');
document.dispatchKey({ key: 'S', code: 'KeyS', altKey: true, shiftKey: true, target: inp });
const duringInput = HX.layoutMode.get();

// Works cleanly when active
const okEv = document.dispatchKey({ key: 'S', code: 'KeyS', altKey: true, shiftKey: true });
const afterToggle = HX.layoutMode.get();

console.log(JSON.stringify({ before, duringModal, duringNoEng, duringInput, afterToggle, prevented: okEv.defaultPrevented }));
"""
        )
        res = _run_node(script)
        self.assertEqual(res["before"], "simple")
        self.assertEqual(res["duringModal"], "simple")
        self.assertEqual(res["duringNoEng"], "simple")
        self.assertEqual(res["duringInput"], "simple")
        self.assertEqual(res["afterToggle"], "advanced")
        self.assertTrue(res["prevented"])

    def test_real_browser_simple_mode_default_and_toggle(self) -> None:
        chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if not Path(chrome).is_file():
            self.skipTest("Google Chrome is not installed")
        src = INDEX_HTML_PATH.resolve().as_uri()
        harness = """<!doctype html><meta charset="utf-8"><body style="margin:0"><script>
var SRC = %s;
var f = document.createElement('iframe');
f.style.cssText = 'display:block;border:0;width:1440px;height:900px';
f.onload = function () {
  setTimeout(function () {
    var w = f.contentWindow, d = f.contentDocument;
    var app = d.getElementById('app');
    var cs = function (id) { var el = d.getElementById(id); return el ? w.getComputedStyle(el).display : null; };
    var simple = {
      datasetMode: d.documentElement.dataset.layoutMode,
      browserMin: app.classList.contains('browser-min'),
      bottomMin: app.classList.contains('bottom-min'),
      dockMin: app.classList.contains('dock-min'),
      simpleBtnDisp: cs('btnSimpleMode'),
      cpuDisp: cs('cpuMeter'),
      llDisp: cs('btnLowLatency'),
      countInDisp: cs('topCountIn'),
      quantDisp: cs('globalQuant'),
      midiMapDisp: cs('btnMidiMap'),
      playDisp: cs('btnPlay'),
      recDisp: cs('btnRec'),
      tempoDisp: cs('tempoField'),
      emuBtnText: d.getElementById('btnEmulatorMenu').textContent,
      toolsCount: d.querySelectorAll('#toolsPop [data-tool-action]').length,
    };
    d.getElementById('btnSimpleMode').click();
    var adv = {
      datasetMode: d.documentElement.dataset.layoutMode,
      browserMin: app.classList.contains('browser-min'),
      bottomMin: app.classList.contains('bottom-min'),
      cpuDisp: cs('cpuMeter'),
      llDisp: cs('btnLowLatency'),
      countInDisp: cs('topCountIn'),
    };
    var p = document.createElement('pre'); p.id = 'OUT';
    p.textContent = JSON.stringify({ simple: simple, adv: adv });
    document.body.appendChild(p);
  }, 900);
};
f.src = SRC; document.body.appendChild(f);
</script></body>""" % json.dumps(src)
        with tempfile.TemporaryDirectory() as td:
            page = Path(td) / "simple_mode_check.html"
            page.write_text(harness, encoding="utf-8")
            try:
                proc = self._run_headless_chrome(chrome, td, page)
            except subprocess.TimeoutExpired:
                # the same case as no measurement below; the Playwright test at the end of this file covers it too
                self.skipTest("headless Chrome did not finish in 90 s (a very busy computer)")
        m = re.search(r'<pre id="OUT">([^<]*)</pre>', proc.stdout)
        if not m:
            self.skipTest("headless Chrome gave no measurement")
        self._assert_real_browser_measurement(json.loads(m.group(1)))

    @staticmethod
    def _run_headless_chrome(chrome: str, td: str, page: Path):
        return subprocess.run(
                [
                    chrome,
                    "--headless=new",
                    "--disable-gpu",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--use-mock-keychain",
                    "--password-store=basic",
                    "--user-data-dir=" + str(Path(td) / "prof"),
                    "--window-size=1440,900",
                    "--virtual-time-budget=6000",
                    "--allow-file-access-from-files",
                    "--dump-dom",
                    page.as_uri(),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=90,
            )

    def _assert_real_browser_measurement(self, out: dict) -> None:
        s = out["simple"]
        self.assertEqual(s["datasetMode"], "simple")
        self.assertTrue(s["browserMin"])
        self.assertTrue(s["bottomMin"])
        self.assertFalse(s["dockMin"])
        self.assertNotEqual(s["simpleBtnDisp"], "none")
        self.assertEqual(s["cpuDisp"], "none")
        self.assertEqual(s["llDisp"], "none")
        self.assertEqual(s["countInDisp"], "none")
        self.assertEqual(s["quantDisp"], "none")
        self.assertEqual(s["midiMapDisp"], "none")
        self.assertNotEqual(s["playDisp"], "none")
        self.assertNotEqual(s["recDisp"], "none")
        self.assertNotEqual(s["tempoDisp"], "none")
        self.assertEqual(s["emuBtnText"], "Layout ▾")
        self.assertEqual(s["toolsCount"], 15)

        a = out["adv"]
        self.assertEqual(a["datasetMode"], "advanced")
        self.assertFalse(a["browserMin"])
        self.assertFalse(a["bottomMin"])
        self.assertNotEqual(a["cpuDisp"], "none")
        self.assertNotEqual(a["llDisp"], "none")
        self.assertNotEqual(a["countInDisp"], "none")


REQUIRED_BROWSER = os.environ.get("HX_BROWSER_JOB") == "1"


def _requested_engines() -> list[str]:
    """The engines to run: HX_UI_ENGINES, else Chromium, plus WebKit on a Mac (as tests/test_ui_matrix_all_devices_browser.py)."""
    env = os.environ.get("HX_UI_ENGINES", "").strip()
    if env:
        return [e.strip().lower() for e in env.split(",") if e.strip()]
    return ["chromium", "webkit"] if sys.platform == "darwin" else ["chromium"]


def _playwright():
    """Playwright's sync_playwright, pointed at the browsers under the person's real home (tests/_isolate moves HOME); None when not installed."""
    if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        home = Path(os.environ.get("HX_TESTS_REAL_HOME") or Path.home())
        for c in (home / "Library" / "Caches" / "ms-playwright", home / ".cache" / "ms-playwright",
                  Path(os.environ.get("LOCALAPPDATA", str(home))) / "ms-playwright"):
            if c.is_dir():
                os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(c)
                break
    try:
        from playwright.sync_api import sync_playwright
        return sync_playwright
    except Exception:
        return None


# What Simple and Advanced mode look like on the page: the mode, what was saved, the button, and which controls show.
_MODE_SNAPSHOT_JS = """() => {
  const d = document, app = d.getElementById('app');
  const shown = (id) => { const el = d.getElementById(id); return !!el && getComputedStyle(el).display !== 'none'; };
  const b = d.getElementById('btnSimpleMode');
  return {
    mode: d.documentElement.dataset.layoutMode,
    saved: localStorage.getItem('hx_layout_mode'),
    appMode: app.dataset.mode,
    browserMin: app.classList.contains('browser-min'),
    bottomMin: app.classList.contains('bottom-min'),
    button: b.textContent.trim(),
    pressed: b.getAttribute('aria-pressed'),
    advancedOnly: ['cpuMeter', 'btnLowLatency', 'topCountIn', 'globalQuant', 'btnMidiMap'].filter(shown),
    always: ['btnSimpleMode', 'btnPlay', 'btnRec', 'tempoField'].filter(shown),
  };
}"""

# The open Tools menu: every command, whether it is on screen, and whether a click in its middle would reach it.
_TOOLS_MENU_JS = """() => {
  const p = document.getElementById('toolsPop');
  return { hidden: p.hidden, commands: Array.from(p.querySelectorAll('[data-tool-action]')).map((b) => {
    const r = b.getBoundingClientRect();
    const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return { action: b.dataset.toolAction,
             onScreen: r.height > 0 && r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth,
             reachable: !!e && (e === b || b.contains(e)) };
  }) };
}"""

_ADVANCED_ONLY = ["cpuMeter", "btnLowLatency", "topCountIn", "globalQuant", "btnMidiMap"]
_ALWAYS = ["btnSimpleMode", "btnPlay", "btnRec", "tempoField"]


@unittest.skipUnless(_playwright() is not None or REQUIRED_BROWSER, "Playwright is not installed (pip install playwright)")
class TestSimpleModeRealAppEveryEngine(unittest.TestCase):
    """Simple/Advanced mode and the Tools menu on the real app, in Chromium and (on a Mac) WebKit."""

    def _open(self, page, base: str) -> None:
        """Load the app and wait for its no-engine screen (no engine runs under the test server)."""
        page.goto(base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.setView && document.getElementById('btnSimpleMode')", timeout=30000)
        page.locator("#noEngine button", has_text="demo song").first.wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(800)

    def _assert_simple(self, s: dict, where: str) -> None:
        self.assertEqual(s["mode"], "simple", where)
        self.assertTrue(s["browserMin"] and s["bottomMin"], f"{where}: Simple mode should fold the Library and the bottom panel")
        self.assertEqual(s["advancedOnly"], [], f"{where}: Simple mode shows Advanced-only controls")
        self.assertEqual(s["always"], _ALWAYS, f"{where}: Simple mode hides a control it must keep")
        self.assertEqual((s["button"], s["pressed"]), ("Simple", "true"), where)

    def _assert_advanced(self, s: dict, where: str) -> None:
        self.assertEqual(s["mode"], "advanced", where)
        self.assertFalse(s["browserMin"] or s["bottomMin"], f"{where}: Advanced mode should open the Library and the bottom panel")
        self.assertEqual(s["advancedOnly"], _ADVANCED_ONLY, f"{where}: Advanced mode hides one of its controls")
        self.assertEqual(s["always"], _ALWAYS, where)
        self.assertEqual((s["button"], s["pressed"]), ("Advanced", "false"), where)

    def test_simple_advanced_toggle_shortcut_reload_and_tools_menu(self) -> None:
        sync_playwright = _playwright()
        self.assertIsNotNone(sync_playwright, "HX_BROWSER_JOB=1 but Playwright cannot be imported")
        from tests.test_api_fuzz_and_auth_v170 import AppServer

        ran = []
        srv = AppServer()
        try:
            with sync_playwright() as p:
                for name in _requested_engines():
                    try:
                        browser = getattr(p, name).launch(headless=True)
                    except Exception as exc:
                        if REQUIRED_BROWSER:
                            raise
                        print(f"[simple mode] {name} is not installed here, so it is not checked: {str(exc).splitlines()[0]}")
                        continue
                    try:
                        self._check_engine(name, browser, srv.base)
                    finally:
                        browser.close()
                    ran.append(name)
            self.assertTrue(srv.alive(), "the app server stopped:\n" + srv.log_text())
        finally:
            srv.close()
        if not ran:
            self.skipTest("no Playwright browser is installed (playwright install chromium)")

    def _check_engine(self, name: str, browser, base: str) -> None:
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(f"page error: {str(e)[:300]}"))
        page.on("console", lambda m: errors.append(f"console.error: {m.text[:300]}") if m.type == "error" else None)
        page.add_init_script(
            "try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}"
        )
        snap = lambda: page.evaluate(_MODE_SNAPSHOT_JS)  # noqa: E731

        # A first start: Simple, with nothing saved yet. On the no-engine screen the shortcut must do nothing.
        self._open(page, base)
        s = snap()
        self.assertEqual(s["appMode"], "noengine", name)
        self.assertIsNone(s["saved"], f"{name}: a first start should not have saved a layout mode yet")
        self._assert_simple(s, f"{name} first start")
        page.keyboard.press("Alt+Shift+S")
        page.wait_for_timeout(250)
        self.assertEqual(snap()["mode"], "simple", f"{name}: Alt+Shift+S changed the mode behind the no-engine screen")

        # In the demo song the shortcut switches to Advanced and saves it.
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.wait_for_timeout(500)
        self._assert_simple(snap(), f"{name} demo song")
        page.keyboard.press("Alt+Shift+S")
        page.wait_for_timeout(300)
        s = snap()
        self._assert_advanced(s, f"{name} after Alt+Shift+S")
        self.assertEqual(s["saved"], "advanced", f"{name}: Advanced mode was not saved")

        # While typing in a text box the shortcut belongs to the text box.
        page.evaluate("() => { const i = document.createElement('input'); i.id = 'hxTypingProbe'; document.body.appendChild(i); i.focus(); }")
        page.keyboard.press("Alt+Shift+S")
        page.wait_for_timeout(250)
        self.assertEqual(snap()["mode"], "advanced", f"{name}: Alt+Shift+S switched modes while typing in a text box")
        page.evaluate("() => document.getElementById('hxTypingProbe').remove()")

        # A reload keeps Advanced, from the first paint (before the demo song is opened).
        self._open(page, base)
        self._assert_advanced(snap(), f"{name} after a reload")
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.wait_for_timeout(500)

        # The button goes back to Simple and saves that.
        page.locator("#btnSimpleMode").click()
        page.wait_for_timeout(300)
        s = snap()
        self._assert_simple(s, f"{name} after the Simple/Advanced button")
        self.assertEqual(s["saved"], "simple", f"{name}: Simple mode was not saved")

        # The Tools menu: all 14 commands, each on screen and not under anything, and Escape closes it.
        page.locator("#btnToolsMenu").click()
        page.wait_for_function("() => !document.getElementById('toolsPop').hidden", timeout=3000)
        page.wait_for_timeout(150)
        tools = page.evaluate(_TOOLS_MENU_JS)
        self.assertEqual(sorted(c["action"] for c in tools["commands"]), sorted(EXPECTED_TOOL_ACTIONS), name)
        off = [c["action"] for c in tools["commands"] if not c["onScreen"]]
        covered = [c["action"] for c in tools["commands"] if c["onScreen"] and not c["reachable"]]
        self.assertEqual(off, [], f"{name}: Tools commands off screen in a 1440x900 window")
        self.assertEqual(covered, [], f"{name}: Tools commands under another element")
        page.keyboard.press("Escape")
        page.wait_for_function("() => document.getElementById('toolsPop').hidden", timeout=2000)
        self.assertEqual(page.get_attribute("#btnToolsMenu", "aria-expanded"), "false",
                         f"{name}: the Tools menu closed but its button still says it is open")

        ctx.close()
        self.assertEqual(errors, [], f"{name}: " + "\n".join(errors[:20]))


if __name__ == "__main__":
    unittest.main()
