"""Tests for HypnoDAW DAW Emulator (GB-style, Ableton Live, PT-style, Logic-style).

Verifies:
- index.html wiring (CSS links, JS scripts, menu/status DOM, pre-paint hx_emulator restore)
- CSS structure, balanced braces, strict [data-emulator="..."] scoping, Safari 15.6.1 compat,
  z-index layering below modals, single-box toolbar rules, and WCAG AA contrast across all 5 layouts
- Node DOM runtime behavior for 5-way emulator switching, persistence, default restore, toolbar
  uniqueness, zero leaked classes/dataset flags, and all four DAW emulator hotkey/tool/pointer
  workflows (GB-style, Ableton Live, PT-style, Logic-style), real HX.commit region ops, and
  keyboard accessibility/noEngine/modal/view guards.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from tests.test_daw_shortcuts import JS_DIR, _DOM_HARNESS, _run_node

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
CSS_DIR = DAW_DIR / "css"
INDEX_HTML_PATH = DAW_DIR / "index.html"

INDEX_HTML_CSS_FILES = (
    "emulator.css",
    "emulator_ableton.css",
    "emulator_pt.css",
    "emulator_logic.css",
    "emulator_fl.css",
    "emulator_reaper.css",
)

EMULATOR_CSS_FILES = (
    "emulator.css",
    "emulator_ableton.css",
    "emulator_pt.css",
    "emulator_logic.css",
    "emulator_gb.css",
    "emulator_fl.css",
    "emulator_reaper.css",
)

EMULATOR_IDS = ("gb", "ableton", "pt", "logic", "fl", "reaper")


def _hex_to_rgb(h: str) -> tuple[float, float, float]:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))


def _rel_lum(hex_color: str) -> float:
    def chan(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def _contrast(c1: str, c2: str) -> float:
    l1, l2 = _rel_lum(c1), _rel_lum(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _extract_emulator_vars(css: str, emu_id: str) -> dict[str, str]:
    cleaned = _strip_css_comments(css)
    pattern = rf'\[data-emulator="{re.escape(emu_id)}"\][^{{]*\{{([^}}]+)\}}'
    m = re.search(pattern, cleaned, re.S)
    if not m:
        return {}
    return {
        k: v.strip()
        for k, v in re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", m.group(1))
    }


# Extend _DOM_HARNESS with localStorage.removeItem, appendChild, firstChild, closest,
# attribute selectors ([data-...]), and document.dispatchEvent / document.dispatchKey.
_EMU_HARNESS_EXTRA = r"""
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
      const [t, c] = sel.split('.');
      return (!t || n.tagName === t.toUpperCase()) && n.classList.contains(c);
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
    el.removeChild = function (c) {
      if (!c) return c;
      const idx = this.children.indexOf(c);
      if (idx >= 0) this.children.splice(idx, 1);
      if (c.parentNode === this) c.parentNode = null;
      if (c.parentElement === this) c.parentElement = null;
      return c;
    };
    el.appendChild = function (c) {
      if (!c) return c;
      if (c.parentNode && c.parentNode !== this && typeof c.parentNode.removeChild === 'function') {
        c.parentNode.removeChild(c);
      }
      c.parentNode = this;
      c.parentElement = this;
      if (!this.children.includes(c)) this.children.push(c);
      return c;
    };
    el.insertBefore = function (c, ref) {
      if (!c) return c;
      if (c.parentNode && typeof c.parentNode.removeChild === 'function') {
        c.parentNode.removeChild(c);
      }
      c.parentNode = this;
      c.parentElement = this;
      const idx = ref ? this.children.indexOf(ref) : -1;
      if (idx >= 0) this.children.splice(idx, 0, c);
      else this.children.push(c);
      return c;
    };
    el.click = function () {
      return this.dispatch('click', { target: this });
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

  document.createElement = function (tag) {
    return enhanceEl(origMakeEl(tag));
  };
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
  document.querySelector = function (sel) {
    if (sel === '#helpOverlay:not([hidden])') return helpOverlay.hidden ? null : helpOverlay;
    return body.querySelector(sel);
  };
  document.querySelectorAll = function (sel) { return body.querySelectorAll(sel); };
  document.readyState = 'complete';
  document.activeElement = document.body;
  window.innerWidth = 1440;
  window.innerHeight = 900;

  // Add standard emulator & transport controls expected by emulator.js / emulator_behaviors.js
  const app = document.createElement('div'); app.id = 'app';
  const mainEl = document.createElement('div'); mainEl.id = 'main'; mainEl.classList.add('main');
  const viewArrange = document.createElement('div'); viewArrange.id = 'viewArrange';
  mainEl.appendChild(viewArrange);
  app.appendChild(mainEl);
  const emuWrap = document.createElement('div'); emuWrap.id = 'emulatorMenuWrap'; emuWrap.classList.add('top-menu');
  const btnEmu = document.createElement('button'); btnEmu.id = 'btnEmulatorMenu'; btnEmu.classList.add('top-menu-btn');
  const emuPop = document.createElement('div'); emuPop.id = 'emulatorPop'; emuPop.classList.add('top-pop'); emuPop.hidden = true;
  for (const id of ['default', 'ableton', 'pt', 'logic']) {
    const opt = document.createElement('button');
    opt.setAttribute('data-emulator-pick', id);
    emuPop.appendChild(opt);
  }
  emuWrap.appendChild(btnEmu);
  emuWrap.appendChild(emuPop);
  const btnViewEmu = document.createElement('button'); btnViewEmu.id = 'btnViewEmulator';
  const statusPill = document.createElement('button'); statusPill.id = 'emuStatusPill'; statusPill.hidden = true;
  const btnDraw = document.createElement('button'); btnDraw.id = 'btnDraw';
  const btnRec = document.createElement('button'); btnRec.id = 'btnRec';
  const btnLoop = document.createElement('button'); btnLoop.id = 'btnLoop';
  const btnMetro = document.createElement('button'); btnMetro.id = 'btnMetro';
  const btnStart = document.createElement('button'); btnStart.id = 'btnStart';
  const togDevices = document.createElement('button'); togDevices.id = 'togDevices';
  const togBrowser = document.createElement('button'); togBrowser.id = 'togBrowser';
  const topCountIn = document.createElement('select'); topCountIn.id = 'topCountIn'; topCountIn.value = '0';
  body.append(app, emuWrap, btnViewEmu, statusPill, btnDraw, btnRec, btnLoop, btnMetro, btnStart, togDevices, togBrowser, topCountIn);
})();
"""


def _emu_harness() -> str:
    return _DOM_HARNESS.replace("__JS_DIR__", json.dumps(str(JS_DIR))) + _EMU_HARNESS_EXTRA


class TestDawEmulatorWiring(unittest.TestCase):
    def test_index_html_links_css_scripts_dom_and_prepaint_restore(self) -> None:
        html = INDEX_HTML_PATH.read_text(encoding="utf-8")

        for css_name in INDEX_HTML_CSS_FILES:
            self.assertIn(f'href="css/{css_name}"', html, f"index.html missing CSS link for {css_name}")

        self.assertIn('<script src="js/emulator.js"></script>', html, "index.html missing js/emulator.js")
        self.assertIn('<script src="js/emulator_behaviors.js"></script>', html, "index.html missing js/emulator_behaviors.js")

        # emulator_behaviors.js must load after emulator.js
        self.assertLess(
            html.index('js/emulator.js'),
            html.index('js/emulator_behaviors.js'),
            "emulator_behaviors.js must load after emulator.js",
        )

        for dom_id in ("emulatorMenuWrap", "btnEmulatorMenu", "emulatorPop", "btnViewEmulator", "emuStatusPill"):
            self.assertIn(f'id="{dom_id}"', html, f"index.html missing #{dom_id}")

        head_end = html.index("</head>")
        head_html = html[:head_end]
        self.assertIn("hx_emulator", head_html, "index.html must restore hx_emulator pre-paint in <head>")
        self.assertIn("dataset.emulator", head_html, "index.html must set dataset.emulator pre-paint in <head>")


class TestDawEmulatorCSS(unittest.TestCase):
    def test_css_files_exist_and_have_balanced_braces(self) -> None:
        for css_name in EMULATOR_CSS_FILES:
            path = CSS_DIR / css_name
            self.assertTrue(path.exists(), f"Missing CSS file: {path}")
            raw = path.read_text(encoding="utf-8")
            self.assertGreater(len(raw.strip()), 0, f"Empty CSS file: {path}")
            cleaned = _strip_css_comments(raw)
            opens = cleaned.count("{")
            closes = cleaned.count("}")
            self.assertEqual(opens, closes, f"Unbalanced braces in {css_name}: {opens} '{{' vs {closes} '}}'")

    def test_emulator_css_strictly_scoped(self) -> None:
        for emu_id in EMULATOR_IDS:
            css = (CSS_DIR / f"emulator_{emu_id}.css").read_text(encoding="utf-8")
            scope = f'[data-emulator="{emu_id}"]'
            self.assertIn(scope, css, f"emulator_{emu_id}.css missing {scope} selector")

            # Verify top-level non-at-rule selector blocks are scoped under [data-emulator="<emu_id>"]
            cleaned = _strip_css_comments(css)
            # Strip @keyframes / @media headers minimally by checking lines before '{'
            # Every rule block outside @keyframes should contain [data-emulator="<emu_id>"]
            depth = 0
            in_keyframes = False
            buf = []
            for ch in cleaned:
                if ch == "{":
                    if depth == 0:
                        sel = "".join(buf).strip()
                        if sel.startswith("@keyframes") or sel.startswith("@-webkit-keyframes"):
                            in_keyframes = True
                        elif sel and not sel.startswith("@"):
                            parts = [p.strip() for p in sel.split(",") if p.strip()]
                            for part in parts:
                                self.assertIn(
                                    scope,
                                    part,
                                    f"Unscoped selector in emulator_{emu_id}.css: {part!r}",
                                )
                    buf = []
                    depth += 1
                elif ch == "}":
                    depth = max(0, depth - 1)
                    if depth == 0:
                        in_keyframes = False
                    buf = []
                else:
                    if depth == 0 and not in_keyframes:
                        buf.append(ch)

    def test_wcag_aa_contrast_all_four_emulators(self) -> None:
        for emu_id in EMULATOR_IDS:
            css = (CSS_DIR / f"emulator_{emu_id}.css").read_text(encoding="utf-8")
            v = _extract_emulator_vars(css, emu_id)
            self.assertTrue(v, f"No CSS custom properties found for emulator '{emu_id}'")
            for tok in ("--bg0", "--bg1", "--bg2", "--bg3", "--tx0", "--tx1", "--tx2", "--tx3", "--acc"):
                self.assertIn(tok, v, f"emulator_{emu_id}.css missing token {tok}")
            for tx in ("--tx0", "--tx1", "--tx2", "--tx3", "--acc"):
                for bg in ("--bg0", "--bg1", "--bg2", "--bg3"):
                    ratio = _contrast(v[tx], v[bg])
                    self.assertGreaterEqual(
                        ratio,
                        4.5,
                        f"Emulator {emu_id}: {tx} ({v[tx]}) on {bg} ({v[bg]}) contrast {ratio:.2f} < 4.5",
                    )

    def test_no_double_boxed_toolbar_and_safe_z_index_and_webkit_order(self) -> None:
        for emu_id in EMULATOR_IDS:
            css = _strip_css_comments((CSS_DIR / f"emulator_{emu_id}.css").read_text(encoding="utf-8"))
            # Never combine #emulatorToolbar and .emu-bar-<id> in the same padding/border rule
            self.assertNotRegex(
                css,
                rf"#emulatorToolbar\s*,\s*html\[data-emulator=\"{emu_id}\"\]\s+\.emu-bar-{emu_id}",
                f"emulator_{emu_id}.css double-boxes #emulatorToolbar and .emu-bar-{emu_id}",
            )
            # -webkit-backdrop-filter must always precede backdrop-filter
            for m in re.finditer(r"\{([^{}]*)\}", css):
                block = m.group(1)
                bf = re.search(r"(?<!-webkit-)backdrop-filter\s*:", block)
                if bf:
                    wbf = re.search(r"-webkit-backdrop-filter\s*:", block)
                    self.assertIsNotNone(wbf, f"emulator_{emu_id}.css missing -webkit-backdrop-filter")
                    self.assertLess(
                        wbf.start(),
                        bf.start(),
                        f"emulator_{emu_id}.css must place -webkit-backdrop-filter before backdrop-filter",
                    )
            # Every floating emulator popover z-index must stay strictly below modals (#settingsOverlay = 120, .overlay = 500)
            for zm in re.finditer(r"z-index\s*:\s*(\d+)", css):
                self.assertLess(int(zm.group(1)), 120, f"emulator_{emu_id}.css z-index {zm.group(1)} collides with modals (>=120)")

        gb_css = (CSS_DIR / "emulator_gb.css").read_text(encoding="utf-8")
        self.assertIn(".tr-island-lcd", gb_css)
        self.assertIn(".emu-gb-scope-pill", gb_css)
        self.assertIn(".emu-gb-quickhelp-pop", gb_css)
        self.assertIn('data-layout-mode="simple"', gb_css)


class TestDawEmulatorRuntime(unittest.TestCase):
    def test_emulator_switching_persistence_and_default_restore(self) -> None:
        script = _emu_harness() + r"""
load('util.js');
load('shortcuts.js');
load('themes.js');
load('emulator.js');
load('emulator_behaviors.js');

const HX = window.HX;
HX.themes.setTheme('midnight');
HX.themes.setScheme('cyan');
HX.setKeymap('reaper');

const initial = {
  id: HX.emulator.get(),
  isDefault: HX.emulator.isDefault(),
  dataset: document.documentElement.dataset.emulator,
  toolbarHidden: document.querySelector('#emulatorToolbar').hidden,
  pillHidden: document.querySelector('#emuStatusPill').hidden,
  theme: HX.themes.getTheme(),
  scheme: HX.themes.getScheme(),
  keymap: HX.getKeymap(),
};

const switches = {};
for (const emu of ['ableton', 'pt', 'logic', 'gb', 'fl', 'reaper']) {
  HX.emulator.set(emu, { silent: true });
  const bar = document.querySelector('#emulatorToolbar');
  const pill = document.querySelector('#emuStatusPill');
  switches[emu] = {
    id: HX.emulator.get(),
    isDefault: HX.emulator.isDefault(),
    dataset: document.documentElement.dataset.emulator,
    stored: window.localStorage.getItem('hx_emulator'),
    keymap: HX.getKeymap(),
    toolbarHidden: bar.hidden,
    toolbarCount: document.querySelectorAll('#emulatorToolbar').length,
    pillHidden: pill.hidden,
    pillText: pill.textContent,
  };
}

// Verify 7-way cycle covers all 7 layouts and returns cleanly without duplicates or leaks
HX.emulator.set('default', { silent: true });
const cycled = [];
for (let i = 0; i < 7; i++) {
  cycled.push(HX.emulator.cycle({ silent: true }));
}
HX.emulator.ensureToolbar();
HX.emulator.ensureMenuItems();
const emuPopEl = document.querySelector('#emulatorPop');
const gbMenuItems = emuPopEl ? emuPopEl.querySelectorAll('[data-emulator-pick="gb"]').length : 0;

const restored = {
  id: HX.emulator.get(),
  isDefault: HX.emulator.isDefault(),
  dataset: document.documentElement.dataset.emulator,
  emuCursor: document.documentElement.dataset.emuCursor || null,
  stored: window.localStorage.getItem('hx_emulator'),
  toolbarHidden: document.querySelector('#emulatorToolbar').hidden,
  toolbarCount: document.querySelectorAll('#emulatorToolbar').length,
  pillHidden: document.querySelector('#emuStatusPill').hidden,
  theme: HX.themes.getTheme(),
  scheme: HX.themes.getScheme(),
  keymap: HX.getKeymap(),
  cycled,
  gbMenuItems,
  emulatorIds: HX.emulator.EMULATORS.map((e) => e.id),
  gbDef: HX.emulator.getDef('gb'),
};

console.log(JSON.stringify({ initial, switches, restored }));
"""
        res = _run_node(script)
        self.assertEqual(res["initial"]["id"], "default")
        self.assertTrue(res["initial"]["isDefault"])
        self.assertTrue(res["initial"]["toolbarHidden"])
        self.assertTrue(res["initial"]["pillHidden"])

        expected_km = {"ableton": "ableton", "pt": "pt", "logic": "logic", "gb": "gb", "fl": "flstudio", "reaper": "reaper"}
        for emu, km in expected_km.items():
            sw = res["switches"][emu]
            self.assertEqual(sw["id"], emu)
            self.assertFalse(sw["isDefault"])
            self.assertEqual(sw["dataset"], emu)
            self.assertEqual(sw["stored"], emu)
            self.assertEqual(sw["keymap"], km)
            self.assertFalse(sw["toolbarHidden"])
            self.assertEqual(sw["toolbarCount"], 1)
            self.assertFalse(sw["pillHidden"])
            self.assertTrue(len(sw["pillText"]) > 0)

        self.assertEqual(res["restored"]["id"], "default")
        self.assertTrue(res["restored"]["isDefault"])
        self.assertEqual(res["restored"]["stored"], "default")
        self.assertIsNone(res["restored"]["emuCursor"])
        self.assertTrue(res["restored"]["toolbarHidden"])
        self.assertEqual(res["restored"]["toolbarCount"], 1)
        self.assertTrue(res["restored"]["pillHidden"])
        self.assertEqual(res["restored"]["theme"], "midnight")
        self.assertEqual(res["restored"]["scheme"], "cyan")
        self.assertEqual(res["restored"]["keymap"], "reaper")
        self.assertEqual(set(res["restored"]["cycled"]), {"default", "gb", "logic", "pt", "ableton", "fl", "reaper"})
        self.assertEqual(res["restored"]["cycled"][-1], "default")
        self.assertEqual(res["restored"]["gbMenuItems"], 1)
        self.assertEqual(res["restored"]["gbDef"]["name"], "GB-style")
        self.assertEqual(res["restored"]["gbDef"]["shortName"], "GB")
        self.assertEqual(res["restored"]["gbDef"]["badge"], "Home Studio")
        self.assertEqual(res["restored"]["gbDef"]["keymap"], "gb")

    def test_ableton_hotkeys_and_click_behaviors(self) -> None:
        script = _emu_harness() + r"""
load('util.js');
load('shortcuts.js');
load('emulator.js');
load('emulator_behaviors.js');

const HX = window.HX;
const log = [];
const clip = { id: 'c1', name: 'Lead', start: 0, len: 8, muted: false };
const track = { id: 't1', name: 'Synth', mute: false, clips: [clip] };
HX.S = { ui: { view: 'arrange', zoom: 1, snap: true, clipId: 'c1', trackId: 't1' }, session: { tracks: [track] } };
HX.findClip = (id) => (id === 'c1' ? { track, clip } : null);
HX.track = (id) => (id === 't1' ? track : null);
const commits = [];
HX.commit = (label, ops) => {
  commits.push({ label, ops });
  log.push(['commit', label]);
  ops.forEach((o) => { if (o.param === 'regionMute') clip.muted = o.after; });
};
HX.zoomBy = (f) => { HX.S.ui.zoom *= f; log.push(['zoomBy', Math.round(f * 100) / 100]); };
HX.zoomFit = (opts) => log.push(['zoomFit', opts]);
HX.arrange = {
  dirty: false,
  stepGrid: (d) => log.push(['stepGrid', d]),
  toggleTriplet: () => log.push(['toggleTriplet']),
  toggleSnap: () => { HX.S.ui.snap = !HX.S.ui.snap; log.push(['toggleSnap', HX.S.ui.snap]); },
};
let drawOn = false;
HX.drawMode = () => drawOn;
document.querySelector('#btnDraw').addEventListener('click', () => { drawOn = !drawOn; log.push(['btnDraw', drawOn]); });
HX.auto = { mode: false, setMode(v) { this.mode = !!v; log.push(['auto', this.mode]); } };
HX.loopSelectedClips = () => log.push(['loopSelectedClips']);
HX.consolidateClip = () => log.push(['consolidateClip']);
HX.play = () => log.push(['play']);

HX.emulator.set('ableton', { silent: true });

document.dispatchKey({ key: 'b' });
const drawAfterB = HX.emulator.getToolState().abletonDraw;
const cursorDraw = document.documentElement.dataset.emuCursor;
const clickInDraw = HX.emulatorBehaviors.resolveClickBehavior('ableton', { onClip: true, relY: 0.5 });

document.dispatchKey({ key: 'b' }); // back off
const clickTitle = HX.emulatorBehaviors.resolveClickBehavior('ableton', { onClip: true, relY: 0.1 });
const clickBody = HX.emulatorBehaviors.resolveClickBehavior('ableton', { onClip: true, relY: 0.6 });
const clickAlt = HX.emulatorBehaviors.resolveClickBehavior('ableton', { onClip: true, relY: 0.5, altKey: true });

document.dispatchKey({ key: 'a' });
const autoAfterA = HX.emulator.getToolState().abletonAuto;
document.dispatchKey({ key: 'z' });
const zoomAfterZ = HX.S.ui.zoom;
document.dispatchKey({ key: 'x' });
const zoomAfterX = HX.S.ui.zoom;
document.dispatchKey({ key: '1', metaKey: true });
document.dispatchKey({ key: '2', metaKey: true });
document.dispatchKey({ key: '3', metaKey: true });
document.dispatchKey({ key: '4', metaKey: true });
document.dispatchKey({ key: '0' });
document.dispatchKey({ key: 'l', metaKey: true });
document.dispatchKey({ key: 'j', metaKey: true });
document.dispatchKey({ key: ' ', shiftKey: true });

console.log(JSON.stringify({
  drawAfterB,
  cursorDraw,
  clickInDraw,
  clickTitle,
  clickBody,
  clickAlt,
  autoAfterA,
  zoomAfterZ,
  zoomAfterX,
  clipMuted: clip.muted,
  snapAfterCmd4: HX.S.ui.snap,
  commits,
  log,
}));
"""
        res = _run_node(script)
        self.assertTrue(res["drawAfterB"])
        self.assertEqual(res["cursorDraw"], "crosshair")
        self.assertEqual(res["clickInDraw"]["action"], "draw")
        self.assertEqual(res["clickTitle"]["action"], "drag-clip")
        self.assertEqual(res["clickBody"]["action"], "place-insert-marker")
        self.assertEqual(res["clickAlt"]["action"], "duplicate-clip")
        self.assertTrue(res["autoAfterA"])
        self.assertGreater(res["zoomAfterZ"], 1.0)
        self.assertAlmostEqual(res["zoomAfterX"], 1.0, places=3)
        self.assertTrue(res["clipMuted"])
        self.assertFalse(res["snapAfterCmd4"])
        mute_ops = [o for c in res["commits"] for o in c["ops"] if o["param"] == "regionMute"]
        self.assertEqual(len(mute_ops), 1)
        self.assertTrue(mute_ops[0]["after"])
        actions = [entry[0] for entry in res["log"]]
        self.assertIn("stepGrid", actions)
        self.assertIn("toggleTriplet", actions)
        self.assertIn("toggleSnap", actions)
        self.assertIn("loopSelectedClips", actions)
        self.assertIn("consolidateClip", actions)
        self.assertIn("play", actions)

    def test_pt_modes_tools_smart_tool_az_focus_and_edit_mix(self) -> None:
        script = _emu_harness() + r"""
load('util.js');
load('shortcuts.js');
load('emulator.js');
load('emulator_behaviors.js');

const HX = window.HX;
const log = [];
const commits = [];
const clip = { id: 'c1', name: 'BassLine', start: 0, len: 8, fadeIn: 0, fadeOut: 0, muted: false };
const t1 = { id: 't1', name: 'Drums', clips: [] };
const t2 = { id: 't2', name: 'Bass', clips: [clip] };
const t3 = { id: 't3', name: 'Vox', clips: [] };
HX.S = { ui: { view: 'arrange', zoom: 1, snap: true, trackId: 't2', clipId: 'c1' }, session: { tracks: [t1, t2, t3] } };
HX.allTracks = () => [t1, t2, t3];
HX.findClip = (id) => (id === 'c1' ? { track: t2, clip } : null);
HX.pos = () => 3;
HX.select = (id) => { HX.S.ui.trackId = id; log.push(['select', id]); };
HX.setView = (v) => { HX.S.ui.view = v; log.push(['setView', v]); };
HX.zoomBy = (f) => { HX.S.ui.zoom *= f; log.push(['zoomBy', f > 1 ? 'in' : 'out']); };
HX.commit = (label, ops) => {
  commits.push({ label, ops });
  log.push(['commit', ops.map((o) => o.param)]);
};
HX.xfade = { shortcut: () => log.push(['crossfade']) };
HX.undo = () => log.push(['undo']);
HX.cutClip = () => log.push(['cut']);
HX.copyClip = () => log.push(['copy']);
HX.pasteClip = () => log.push(['paste']);
HX.addTrack = (kind) => log.push(['addTrack', kind]);
HX.toggleRec = () => log.push(['record']);

HX.emulator.set('pt', { silent: true });

// Edit Modes F1-F4
document.dispatchKey({ key: 'F1' });
const modeF1 = HX.emulator.getToolState().ptMode;
document.dispatchKey({ key: 'F2' });
const modeF2 = HX.emulator.getToolState().ptMode;
const snapAfterF2 = HX.S.ui.snap;
document.dispatchKey({ key: 'F3' });
const modeF3 = HX.emulator.getToolState().ptMode;
document.dispatchKey({ key: 'F4' });
const modeF4 = HX.emulator.getToolState().ptMode;
const snapAfterF4 = HX.S.ui.snap;

// Edit Tools F5-F10 + Esc cycle
const tools = {};
for (const fk of ['F5', 'F6', 'F7', 'F8', 'F9', 'F10']) {
  if (fk === 'F7') {
    document.dispatchKey({ key: 'F7' });
    tools.F6_F7_smart = HX.emulator.getToolState().ptTool;
    continue;
  }
  document.dispatchKey({ key: fk });
  tools[fk] = HX.emulator.getToolState().ptTool;
}
document.dispatchKey({ key: 'Escape' });
tools.afterEsc = HX.emulator.getToolState().ptTool;

// Smart Tool spatial hit-testing
const zones = {
  topLeftFade: HX.emulatorBehaviors.resolvePtSmartToolZone(5, 5, 100, 60),
  topRightFade: HX.emulatorBehaviors.resolvePtSmartToolZone(95, 5, 100, 60),
  leftTrim: HX.emulatorBehaviors.resolvePtSmartToolZone(5, 40, 100, 60),
  rightTrim: HX.emulatorBehaviors.resolvePtSmartToolZone(95, 40, 100, 60),
  upperSelector: HX.emulatorBehaviors.resolvePtSmartToolZone(50, 15, 100, 60),
  lowerGrabber: HX.emulatorBehaviors.resolvePtSmartToolZone(50, 45, 100, 60),
};

// Commands Keyboard Focus (a..z)
document.dispatchKey({ key: 'r' });
document.dispatchKey({ key: 't' });
document.dispatchKey({ key: 'a' });
document.dispatchKey({ key: 's' });
document.dispatchKey({ key: 'b' });
document.dispatchKey({ key: 'd' });
document.dispatchKey({ key: 'g' });
document.dispatchKey({ key: 'f' });
document.dispatchKey({ key: 'z' });
document.dispatchKey({ key: 'x' });
document.dispatchKey({ key: 'c' });
document.dispatchKey({ key: 'v' });
document.dispatchKey({ key: 'n' });
const followAfterN = HX.emulator.getToolState().ptInsertionFollowsPlayback;
document.dispatchKey({ key: 'p' });
const trackAfterP = HX.S.ui.trackId;
document.dispatchKey({ key: ';' });
const trackAfterSemi = HX.S.ui.trackId;

// Disable a..z focus -> 'b' should NOT be intercepted
HX.emulator.setToolState({ ptKeyboardFocus: false });
const evBWhenOff = document.dispatchKey({ key: 'b' });

// Global PT keys: ⌘=, ⇧⌘N, ⇧⌥⌘N, F12
document.dispatchKey({ key: '=', metaKey: true });
const viewAfterCmdEq = HX.S.ui.view;
document.dispatchKey({ key: '=', metaKey: true });
const viewAfterCmdEq2 = HX.S.ui.view;
document.dispatchKey({ key: 'N', metaKey: true, shiftKey: true });
document.dispatchKey({ key: 'N', metaKey: true, shiftKey: true, altKey: true });
document.dispatchKey({ key: 'F12' });

console.log(JSON.stringify({
  modeF1, modeF2, snapAfterF2, modeF3, modeF4, snapAfterF4,
  tools, zones, followAfterN, trackAfterP, trackAfterSemi,
  bHandledWhenFocusOff: evBWhenOff.defaultPrevented,
  viewAfterCmdEq, viewAfterCmdEq2,
  commits,
  log,
}));
"""
        res = _run_node(script)
        self.assertEqual(res["modeF1"], "shuffle")
        self.assertEqual(res["modeF2"], "slip")
        self.assertFalse(res["snapAfterF2"])
        self.assertEqual(res["modeF3"], "spot")
        self.assertEqual(res["modeF4"], "grid")
        self.assertTrue(res["snapAfterF4"])

        self.assertEqual(res["tools"]["F5"], "zoomer")
        self.assertEqual(res["tools"]["F6"], "trim")
        self.assertEqual(res["tools"]["F6_F7_smart"], "smart")
        self.assertEqual(res["tools"]["F8"], "grabber")
        self.assertEqual(res["tools"]["F9"], "scrubber")
        self.assertEqual(res["tools"]["F10"], "pencil")
        self.assertEqual(res["tools"]["afterEsc"], "smart")

        self.assertEqual(res["zones"]["topLeftFade"], "fade")
        self.assertEqual(res["zones"]["topRightFade"], "fade")
        self.assertEqual(res["zones"]["leftTrim"], "trim")
        self.assertEqual(res["zones"]["rightTrim"], "trim")
        self.assertEqual(res["zones"]["upperSelector"], "selector")
        self.assertEqual(res["zones"]["lowerGrabber"], "grabber")

        self.assertTrue(res["followAfterN"])
        self.assertEqual(res["trackAfterP"], "t1")
        self.assertEqual(res["trackAfterSemi"], "t2")
        self.assertFalse(res["bHandledWhenFocusOff"])
        self.assertEqual(res["viewAfterCmdEq"], "mixer")
        self.assertEqual(res["viewAfterCmdEq2"], "arrange")

        all_ops = [op for c in res["commits"] for op in c["ops"]]
        trim_ops = [o for o in all_ops if o["param"] == "regionTrim"]
        split_ops = [o for o in all_ops if o["param"] == "regionSplit"]
        fade_ops = [o for o in all_ops if o["param"] == "regionFades"]
        self.assertEqual(len(trim_ops), 2)
        self.assertEqual(trim_ops[0]["before"], {"start": 0, "len": 8})
        self.assertEqual(trim_ops[0]["after"], {"start": 3, "len": 5})
        self.assertEqual(trim_ops[1]["after"], {"start": 0, "len": 3})
        self.assertEqual(len(split_ops), 1)
        self.assertEqual(split_ops[0]["key"], "c1")
        self.assertEqual(split_ops[0]["before"]["len"], 8)
        self.assertEqual(split_ops[0]["after"], 3)
        self.assertEqual(len(fade_ops), 2)
        self.assertGreater(fade_ops[0]["after"]["fin"], 0)
        self.assertGreater(fade_ops[1]["after"]["fout"], 0)

        actions = [e[0] for e in res["log"]]
        for expected in ("zoomBy", "commit", "crossfade", "undo", "cut", "copy", "paste", "addTrack", "record"):
            self.assertIn(expected, actions)

    def test_logic_hotkeys_floating_tool_menu_and_cmd_click(self) -> None:
        script = _emu_harness() + r"""
load('util.js');
load('shortcuts.js');
load('emulator.js');
load('emulator_behaviors.js');

const HX = window.HX;
const log = [];
const commits = [];
let beat = 4;
const clip = { id: 'c1', name: 'Piano', start: 0, len: 8, muted: false };
const track = { id: 't1', name: 'Keys', clips: [clip] };
HX.S = { ui: { view: 'arrange', zoom: 1, clipId: 'c1', trackId: 't1' }, transport: { loop: false }, session: { tracks: [track] } };
HX.findClip = (id) => (id === 'c1' ? { track, clip } : null);
HX.pos = () => beat;
HX.locate = (b) => { beat = b; log.push(['locate', b]); };
HX.setView = (v) => { HX.S.ui.view = v; log.push(['setView', v]); };
HX.zoomBy = (f) => { HX.S.ui.zoom *= f; log.push(['zoomBy', f > 1 ? 'in' : 'out']); };
HX.loopSelectedClips = () => log.push(['loopSel']);
HX.toggleLoop = () => { HX.S.transport.loop = !HX.S.transport.loop; log.push(['loop', HX.S.transport.loop]); };
HX.commit = (label, ops) => {
  commits.push({ label, ops });
  ops.forEach((o) => { if (o.param === 'regionMute') clip.muted = o.after; });
  log.push(['commit', ops.map((o) => o.param)]);
};
document.querySelector('#btnRec').addEventListener('click', () => log.push(['btnRec']));
document.querySelector('#btnLoop').addEventListener('click', () => { HX.S.transport.loop = !HX.S.transport.loop; log.push(['btnLoop', HX.S.transport.loop]); });
document.querySelector('#btnMetro').addEventListener('click', () => log.push(['btnMetro']));
document.querySelector('#togDevices').addEventListener('click', () => log.push(['togDevices']));
document.querySelector('#togBrowser').addEventListener('click', () => log.push(['togBrowser']));
document.querySelector('#btnStart').addEventListener('click', () => { beat = 0; log.push(['btnStart']); });

HX.emulator.set('logic', { silent: true });

// Transport & View hotkeys
document.dispatchKey({ key: 'r' });
document.dispatchKey({ key: 'c' });
document.dispatchKey({ key: 'k' });
document.dispatchKey({ key: 'x' });
const viewAfterX = HX.S.ui.view;
document.dispatchKey({ key: 'b' });
document.dispatchKey({ key: 'y' });
document.dispatchKey({ key: 't', metaKey: true });
document.dispatchKey({ key: 'r', metaKey: true });
document.dispatchKey({ key: 'j', metaKey: true });
document.dispatchKey({ key: 'u', metaKey: true });
document.dispatchKey({ key: 'm', ctrlKey: true });

// Rewind / Forward 1 bar and 8 bars
beat = 16;
document.dispatchKey({ key: '.' });
const beatAfterDot = beat;
document.dispatchKey({ key: ',' });
const beatAfterComma = beat;
document.dispatchKey({ key: '.', shiftKey: true });
const beatAfterShiftDot = beat;

// T Floating Tool Menu + CSS class alignment + second-key selection + Escape
document.dispatchKey({ key: 't' });
const menuOpen1 = HX.emulatorBehaviors.isLogicToolMenuOpen();
const popEl = document.querySelector('#logicToolPopover');
const popClasses = popEl ? popEl.className : '';
const hdrClasses = popEl && popEl.children[0] ? popEl.children[0].className : '';
const itemClasses = popEl && popEl.children[1] ? popEl.children[1].className : '';
document.dispatchKey({ key: 'i' });
const menuAfterI = HX.emulatorBehaviors.isLogicToolMenuOpen();
const toolAfterI = HX.emulator.getToolState().logicMainTool;

document.dispatchKey({ key: 't' });
document.dispatchKey({ key: 'm' });
const toolAfterM = HX.emulator.getToolState().logicMainTool;

document.dispatchKey({ key: 't' });
document.dispatchKey({ key: 't' });
const toolAfterT = HX.emulator.getToolState().logicMainTool;

document.dispatchKey({ key: 't' });
const menuOpenEsc = HX.emulatorBehaviors.isLogicToolMenuOpen();
document.dispatchKey({ key: 'Escape' });
const menuAfterEsc = HX.emulatorBehaviors.isLogicToolMenuOpen();

// Main Tool vs ⌘-Click Tool resolution
HX.emulator.setToolState({ logicMainTool: 'pointer', logicCmdTool: 'marquee' });
const normalClick = HX.emulatorBehaviors.resolveClickBehavior('logic', { metaKey: false });
const cmdClick = HX.emulatorBehaviors.resolveClickBehavior('logic', { metaKey: true });
HX.emulator.setToolState({ logicMainTool: 'scissors' });
const scissorsClick = HX.emulatorBehaviors.resolveClickBehavior('logic', { metaKey: false });

console.log(JSON.stringify({
  viewAfterX,
  clipMuted: clip.muted,
  beatAfterDot,
  beatAfterComma,
  beatAfterShiftDot,
  menuOpen1,
  popClasses,
  hdrClasses,
  itemClasses,
  menuAfterI,
  toolAfterI,
  toolAfterM,
  toolAfterT,
  menuOpenEsc,
  menuAfterEsc,
  normalClick,
  cmdClick,
  scissorsClick,
  commits,
  log,
}));
"""
        res = _run_node(script)
        self.assertEqual(res["viewAfterX"], "mixer")
        self.assertTrue(res["clipMuted"])
        self.assertEqual(res["beatAfterDot"], 20)
        self.assertEqual(res["beatAfterComma"], 16)
        self.assertEqual(res["beatAfterShiftDot"], 48)

        self.assertTrue(res["menuOpen1"])
        self.assertIn("emu-logic-tool-pop", res["popClasses"])
        self.assertIn("emu-tool-pop-hdr", res["hdrClasses"])
        self.assertIn("emu-tool-item", res["itemClasses"])
        self.assertFalse(res["menuAfterI"])
        self.assertEqual(res["toolAfterI"], "scissors")
        self.assertEqual(res["toolAfterM"], "mute")
        self.assertEqual(res["toolAfterT"], "pointer")
        self.assertTrue(res["menuOpenEsc"])
        self.assertFalse(res["menuAfterEsc"])

        self.assertEqual(res["normalClick"]["tool"], "pointer")
        self.assertFalse(res["normalClick"]["isCmdTool"])
        self.assertEqual(res["normalClick"]["action"], "select-move")
        self.assertEqual(res["cmdClick"]["tool"], "marquee")
        self.assertTrue(res["cmdClick"]["isCmdTool"])
        self.assertEqual(res["cmdClick"]["action"], "marquee-select")
        self.assertEqual(res["scissorsClick"]["tool"], "scissors")
        self.assertEqual(res["scissorsClick"]["action"], "split-clip")

        op_params = [o["param"] for c in res["commits"] for o in c["ops"]]
        for expected_op in ("regionSplit", "regionDuplicate", "regionConsolidate", "regionMute"):
            self.assertIn(expected_op, op_params)

        actions = [e[0] for e in res["log"]]
        for expected in ("btnRec", "btnLoop", "btnMetro", "togDevices", "togBrowser", "commit", "loopSel"):
            self.assertIn(expected, actions)

    def test_keyboard_guards_noengine_modal_controls_and_review_view(self) -> None:
        script = _emu_harness() + r"""
load('util.js');
load('shortcuts.js');
load('emulator.js');
load('emulator_behaviors.js');

const HX = window.HX;
HX.S = { ui: { view: 'arrange', zoom: 1 }, session: { tracks: [] } };
let noEng = false;
let modal = false;
HX.noEngineScreen = () => noEng;
HX.modalOpen = () => modal;
HX.emulator.set('logic', { silent: true });

// 1. noEngineScreen blocks all emulator keys
noEng = true;
const evNoEng = document.dispatchKey({ key: 't' });
noEng = false;

// 2. modalOpen blocks keys EXCEPT Escape closing #logicToolPopover
document.dispatchKey({ key: 't' });
const menuBeforeModalEsc = HX.emulatorBehaviors.isLogicToolMenuOpen();
modal = true;
const evModalKey = document.dispatchKey({ key: 'r' });
const evModalEsc = document.dispatchKey({ key: 'Escape' });
const menuAfterModalEsc = HX.emulatorBehaviors.isLogicToolMenuOpen();
modal = false;

// 3. Native interactive controls preserve Enter / Space / Shift+Space
const btn = document.createElement('button');
const roleBtn = document.createElement('div');
roleBtn.setAttribute('role', 'button');
document.body.append(btn, roleBtn);
const evEnterOnBtn = document.dispatchKey({ key: 'Enter', target: btn });
HX.emulator.set('ableton', { silent: true });
const evShiftSpaceOnRoleBtn = document.dispatchKey({ key: ' ', shiftKey: true, target: roleBtn });

// 4. Review view does NOT intercept single-key shortcuts
HX.S.ui.view = 'review';
const evReviewB = document.dispatchKey({ key: 'b' });
const evReviewA = document.dispatchKey({ key: 'a' });
HX.emulator.set('logic', { silent: true });
const evReviewT = document.dispatchKey({ key: 't' });
const evReviewR = document.dispatchKey({ key: 'r' });

console.log(JSON.stringify({
  noEngPrevented: evNoEng.defaultPrevented,
  menuBeforeModalEsc,
  modalKeyPrevented: evModalKey.defaultPrevented,
  modalEscPrevented: evModalEsc.defaultPrevented,
  menuAfterModalEsc,
  enterOnBtnPrevented: evEnterOnBtn.defaultPrevented,
  shiftSpaceOnRoleBtnPrevented: evShiftSpaceOnRoleBtn.defaultPrevented,
  reviewPrevented: [
    evReviewB.defaultPrevented,
    evReviewA.defaultPrevented,
    evReviewT.defaultPrevented,
    evReviewR.defaultPrevented,
  ],
}));
"""
        res = _run_node(script)
        self.assertFalse(res["noEngPrevented"])
        self.assertTrue(res["menuBeforeModalEsc"])
        self.assertFalse(res["modalKeyPrevented"])
        self.assertTrue(res["modalEscPrevented"])
        self.assertFalse(res["menuAfterModalEsc"])
        self.assertFalse(res["enterOnBtnPrevented"])
        self.assertFalse(res["shiftSpaceOnRoleBtnPrevented"])
        self.assertEqual(res["reviewPrevented"], [False, False, False, False])

    def test_toolbar_wiring_popover_bubbling_editor_sync_and_snap_sync(self):
        logic_css = (CSS_DIR / "emulator_logic.css").read_text(encoding="utf-8")
        m = re.search(r'html\[data-emulator="logic"\]\s+\.emu-logic-tool-pop\s*\{([^}]*)\}', logic_css)
        self.assertIsNotNone(m, "Missing .emu-logic-tool-pop rule in emulator_logic.css")
        self.assertIn("position: fixed", m.group(1))

        script = _emu_harness() + r"""
load('util.js');
load('shortcuts.js');
load('themes.js');
load('emulator.js');
load('emulator_behaviors.js');
const HX = window.HX;
HX.S = { ui: { view: 'arrange', zoom: 1, snap: true, bottomOpen: false }, session: { tracks: [] } };
HX.arrange = { dirty: false };

// 1. Bubbling click on #btnLogicToolMenu toggles open then closed without self-cancelling
//    and anchors #logicToolPopover beneath #btnLogicToolMenu via numeric (x, y)
HX.emulator.set('logic', { silent: true });
const btnToolMenu = document.querySelector('#btnLogicToolMenu');
btnToolMenu.getBoundingClientRect = () => ({ left: 500, top: 40, bottom: 64, width: 60, height: 24 });
function dispatchBubblingClick(el) {
  let stopped = false;
  const ev = {
    type: 'click',
    target: el,
    currentTarget: el,
    stopPropagation() { stopped = true; },
    preventDefault() {},
  };
  el.dispatch('click', ev);
  if (!stopped) document.dispatch('click', ev);
}
dispatchBubblingClick(btnToolMenu);
const openAfterFirstClick = HX.emulatorBehaviors.isLogicToolMenuOpen();
const toolPop = document.querySelector('#logicToolPopover');
const toolPopLeft = toolPop ? toolPop.style.left : '';
const toolPopTop = toolPop ? toolPop.style.top : '';
dispatchBubblingClick(btnToolMenu);
const openAfterSecondClick = HX.emulatorBehaviors.isLogicToolMenuOpen();

// 2. #btnLogicEditor syncs .on and aria-pressed with HX.toggleBottom / bottomOpen
HX.S.ui.bottomOpen = false;
HX.toggleBottom = () => { HX.S.ui.bottomOpen = !HX.S.ui.bottomOpen; };
HX.emulator.syncToolbarState();
const btnEditor = document.querySelector('#btnLogicEditor');
const editorBefore = btnEditor.getAttribute('aria-pressed');
btnEditor.click();
const editorAfter = btnEditor.getAttribute('aria-pressed');
const editorOnAfter = btnEditor.classList.contains('on');

// 3. PT Edit Mode click & F2/F4 call HX.arrange.toggleSnap() when snap changes
HX.emulator.set('pt', { silent: true });
let toggleSnapCalls = 0;
HX.S.ui.snap = true;
HX.arrange.toggleSnap = () => { toggleSnapCalls++; HX.S.ui.snap = !HX.S.ui.snap; };
const slipBtn = document.querySelector('[data-pt-mode="slip"]');
const gridBtn = document.querySelector('[data-pt-mode="grid"]');
slipBtn.click();
const snapAfterSlipClick = HX.S.ui.snap;
const callsAfterSlipClick = toggleSnapCalls;
gridBtn.click();
const snapAfterGridClick = HX.S.ui.snap;
const callsAfterGridClick = toggleSnapCalls;
document.dispatchKey({ key: 'F2' });
const snapAfterF2 = HX.S.ui.snap;
const callsAfterF2 = toggleSnapCalls;

console.log(JSON.stringify({
  openAfterFirstClick,
  toolPopLeft,
  toolPopTop,
  openAfterSecondClick,
  editorBefore,
  editorAfter,
  editorOnAfter,
  snapAfterSlipClick,
  callsAfterSlipClick,
  snapAfterGridClick,
  callsAfterGridClick,
  snapAfterF2,
  callsAfterF2,
}));
"""
        res = _run_node(script)
        self.assertTrue(res["openAfterFirstClick"])
        self.assertEqual(res["toolPopLeft"], "500px")
        self.assertEqual(res["toolPopTop"], "68px")
        self.assertFalse(res["openAfterSecondClick"])
        self.assertEqual(res["editorBefore"], "false")
        self.assertEqual(res["editorAfter"], "true")
        self.assertTrue(res["editorOnAfter"])
        self.assertFalse(res["snapAfterSlipClick"])
        self.assertEqual(res["callsAfterSlipClick"], 1)
        self.assertTrue(res["snapAfterGridClick"])
        self.assertEqual(res["callsAfterGridClick"], 2)
        self.assertFalse(res["snapAfterF2"])
        self.assertEqual(res["callsAfterF2"], 3)

    def test_rewind_forward_and_end_move_the_playhead_from_where_it_is(self):
        res = _run_node(_emu_harness() + r"""
load('util.js');
load('shortcuts.js');
load('themes.js');
load('emulator.js');
const HX = window.HX;
HX.S = { ui: { view: 'arrange', zoom: 1, snap: true }, session: { tracks: [] } };
let at = 16;
HX.pos = () => at;
HX.locate = (b) => { at = b; };
HX.timeOps = { songEndBeats: () => 96 };
const went = [];
const press = (id) => { document.querySelector(id).click(); went.push(at); };
HX.emulator.set('pt', { silent: true });
press('#btnPtFfw'); press('#btnPtFfw'); press('#btnPtRew'); press('#btnPtEnd');
console.log(JSON.stringify({ went }));
""")
        self.assertEqual(res["went"], [20, 24, 20, 96])

    def test_gb_style_hotkeys_smart_controls_scope_quick_help_and_clean_switch(self) -> None:
        script = _emu_harness() + r"""
load('util.js');
load('shortcuts.js');
load('themes.js');
load('emulator.js');
load('emulator_behaviors.js');

const HX = window.HX;
const log = [];
const commits = [];
let beat = 8;
const clip = { id: 'c1', name: 'Acoustic', start: 0, len: 16, muted: false };
const t1 = { id: 't1', name: 'Guitar', clips: [clip] };
const master = { id: 'master', name: 'Master', isMaster: true, clips: [] };
HX.S = {
  ui: { view: 'arrange', zoom: 1, clipId: 'c1', trackId: 't1', bottomOpen: false, countIn: '0' },
  transport: { loop: false },
  session: { tracks: [t1], master },
};
HX.findClip = (id) => (id === 'c1' ? { track: t1, clip } : null);
HX.pos = () => beat;
HX.locate = (b) => { beat = b; log.push(['locate', b]); };
HX.select = (id) => { HX.S.ui.trackId = id; log.push(['select', id]); };
HX.openMasterDevices = () => { HX.S.ui.trackId = master.id; HX.S.ui.bottomOpen = true; log.push(['openMasterDevices']); };
HX.toggleBottom = () => { HX.S.ui.bottomOpen = !HX.S.ui.bottomOpen; log.push(['toggleBottom', HX.S.ui.bottomOpen]); };
HX.zoomBy = (f) => { HX.S.ui.zoom *= f; log.push(['zoomBy', f > 1 ? 'in' : 'out']); };
HX.toggleLoop = () => { HX.S.transport.loop = !HX.S.transport.loop; log.push(['loop', HX.S.transport.loop]); };
HX.commit = (label, ops) => {
  commits.push({ label, ops });
  ops.forEach((o) => { if (o.param === 'regionMute') clip.muted = o.after; });
};
document.querySelector('#btnRec').addEventListener('click', () => log.push(['btnRec']));
document.querySelector('#btnLoop').addEventListener('click', () => { HX.S.transport.loop = !HX.S.transport.loop; log.push(['btnLoop']); });
document.querySelector('#btnMetro').addEventListener('click', () => log.push(['btnMetro']));
document.querySelector('#togDevices').addEventListener('click', () => { HX.S.ui.bottomOpen = !HX.S.ui.bottomOpen; log.push(['togDevices']); });
document.querySelector('#togBrowser').addEventListener('click', () => log.push(['togBrowser']));
document.querySelector('#btnStart').addEventListener('click', () => { beat = 0; log.push(['btnStart']); });

HX.emulator.set('gb', { silent: true });

// Smart Controls Track / Master pill
document.querySelector('#btnGbScopeMaster').click();
const afterMasterClick = {
  scope: HX.emulator.getToolState().gbSmartControlsTab,
  trackId: HX.S.ui.trackId,
  masterPressed: document.querySelector('#btnGbScopeMaster').getAttribute('aria-pressed'),
  trackPressed: document.querySelector('#btnGbScopeTrack').getAttribute('aria-pressed'),
};
document.querySelector('#btnGbScopeTrack').click();
const afterTrackClick = {
  scope: HX.emulator.getToolState().gbSmartControlsTab,
  trackId: HX.S.ui.trackId,
  masterPressed: document.querySelector('#btnGbScopeMaster').getAttribute('aria-pressed'),
  trackPressed: document.querySelector('#btnGbScopeTrack').getAttribute('aria-pressed'),
};

// Count-In toggle via Shift+K and button
document.dispatchKey({ key: 'K', shiftKey: true });
const ciAfterKey = document.querySelector('#topCountIn').value;
const ciBtnOn = document.querySelector('#btnGbCountIn').getAttribute('aria-pressed');
document.querySelector('#btnGbCountIn').click();
const ciAfterBtn = document.querySelector('#topCountIn').value;

// Quick Help open (I), viewport clamp when opened near bottom-right, Escape closes
document.dispatchKey({ key: 'i' });
const qhOpenAfterI = HX.emulatorBehaviors.isGbQuickHelpOpen();
const qhClassOnApp = document.querySelector('#app').classList.contains('gb-quick-help-open');
HX.emulatorBehaviors.openGbQuickHelp(1420, 880);
const qhPop = document.querySelector('#gbQuickHelpPop');
const qhClampedLeft = parseInt(qhPop.style.left, 10);
const qhClampedTop = parseInt(qhPop.style.top, 10);
document.dispatchKey({ key: 'Escape' });
const qhAfterEsc = HX.emulatorBehaviors.isGbQuickHelpOpen();

// Transport, views & region edits in GB-style
document.dispatchKey({ key: 'r' });
document.dispatchKey({ key: 'c' });
document.dispatchKey({ key: 'k' });
document.dispatchKey({ key: 'b' });
document.dispatchKey({ key: 'y' });
document.dispatchKey({ key: 't', metaKey: true });
document.dispatchKey({ key: 'r', metaKey: true });
document.dispatchKey({ key: 'j', metaKey: true });
document.dispatchKey({ key: 'm', ctrlKey: true });
document.dispatchKey({ key: '.' });
const beatAfterDot = beat;
document.dispatchKey({ key: 'Enter' });
const beatAfterEnter = beat;

// Click behavior: Alt-click duplicates on clip, default otherwise
const clickNormal = HX.emulatorBehaviors.resolveClickBehavior('gb', { onClip: true, altKey: false });
const clickAlt = HX.emulatorBehaviors.resolveClickBehavior('gb', { onClip: true, altKey: true });

// Open Quick Help & Logic inspector default-open + toggle, then switch away -> zero leaked state
HX.emulatorBehaviors.openGbQuickHelp();
HX.emulator.set('logic', { silent: true });
const logicHadInspector = document.querySelector('#app').classList.contains('logic-inspector-open');
// Pressing 'i' toggles Inspector off, pressing 'i' again brings it back on
document.dispatchKey({ key: 'i' });
document.dispatchKey({ key: 'i' });
// Also verify Logic tool menu clamps inside viewport when opened near edge
HX.emulatorBehaviors.openLogicToolMenu(1420, 880);
const logicPop = document.querySelector('#logicToolPopover');
const logicClampedLeft = parseInt(logicPop.style.left, 10);
const logicClampedTop = parseInt(logicPop.style.top, 10);

HX.emulator.set('default', { silent: true });
const cleanAfterDefault = {
  qhOpen: HX.emulatorBehaviors.isGbQuickHelpOpen(),
  logicPopOpen: HX.emulatorBehaviors.isLogicToolMenuOpen(),
  hasLogicInspector: document.querySelector('#app').classList.contains('logic-inspector-open'),
  hasGbQuickHelp: document.querySelector('#app').classList.contains('gb-quick-help-open'),
  emuCursor: document.documentElement.dataset.emuCursor || null,
  toolbarCount: document.querySelectorAll('#emulatorToolbar').length,
};

// Verify .hx-open-ov modal blocks GB-style keys even if HX.modalOpen isn't overriding it
HX.emulator.set('gb', { silent: true });
const openOv = document.createElement('div');
openOv.classList.add('overlay', 'hx-open-ov');
openOv.hidden = false;
document.body.appendChild(openOv);
const evBlockedByOpenOv = document.dispatchKey({ key: 'r' });
openOv.hidden = true;

console.log(JSON.stringify({
  afterMasterClick,
  afterTrackClick,
  ciAfterKey,
  ciBtnOn,
  ciAfterBtn,
  qhOpenAfterI,
  qhClassOnApp,
  qhClampedLeft,
  qhClampedTop,
  qhAfterEsc,
  beatAfterDot,
  beatAfterEnter,
  clipMuted: clip.muted,
  clickNormal,
  clickAlt,
  logicHadInspector,
  logicClampedLeft,
  logicClampedTop,
  cleanAfterDefault,
  blockedByOpenOv: !evBlockedByOpenOv.defaultPrevented,
  shortcutsCount: HX.emulatorBehaviors.getShortcutsForEmulator('gb').length,
  opParams: commits.flatMap((c) => c.ops.map((o) => o.param)),
  actions: log.map((x) => x[0]),
}));
"""
        res = _run_node(script)
        self.assertEqual(res["afterMasterClick"]["scope"], "master")
        self.assertEqual(res["afterMasterClick"]["trackId"], "master")
        self.assertEqual(res["afterMasterClick"]["masterPressed"], "true")
        self.assertEqual(res["afterMasterClick"]["trackPressed"], "false")
        self.assertEqual(res["afterTrackClick"]["scope"], "track")
        self.assertEqual(res["afterTrackClick"]["trackId"], "t1")
        self.assertEqual(res["afterTrackClick"]["trackPressed"], "true")
        self.assertEqual(res["ciAfterKey"], "1")
        self.assertEqual(res["ciBtnOn"], "true")
        self.assertEqual(res["ciAfterBtn"], "0")
        self.assertTrue(res["qhOpenAfterI"])
        self.assertTrue(res["qhClassOnApp"])
        self.assertLessEqual(res["qhClampedLeft"], 1440 - 352)
        self.assertLessEqual(res["qhClampedTop"], 900 - 260)
        self.assertFalse(res["qhAfterEsc"])
        self.assertEqual(res["beatAfterDot"], 12)
        self.assertEqual(res["beatAfterEnter"], 0)
        self.assertTrue(res["clipMuted"])
        self.assertEqual(res["clickNormal"]["action"], "select-move")
        self.assertEqual(res["clickAlt"]["action"], "duplicate-clip")
        self.assertTrue(res["logicHadInspector"])
        self.assertLessEqual(res["logicClampedLeft"], 1440 - 220)
        self.assertLessEqual(res["logicClampedTop"], 900 - 250)
        self.assertFalse(res["cleanAfterDefault"]["qhOpen"])
        self.assertFalse(res["cleanAfterDefault"]["logicPopOpen"])
        self.assertFalse(res["cleanAfterDefault"]["hasLogicInspector"])
        self.assertFalse(res["cleanAfterDefault"]["hasGbQuickHelp"])
        self.assertIsNone(res["cleanAfterDefault"]["emuCursor"])
        self.assertEqual(res["cleanAfterDefault"]["toolbarCount"], 1)
        self.assertTrue(res["blockedByOpenOv"])
        self.assertGreaterEqual(res["shortcutsCount"], 6)
        for op in ("regionSplit", "regionDuplicate", "regionConsolidate", "regionMute"):
            self.assertIn(op, res["opParams"])
        for act in ("openMasterDevices", "btnRec", "btnLoop", "btnMetro", "togDevices", "togBrowser", "btnStart"):
            self.assertIn(act, res["actions"])


if __name__ == "__main__":
    unittest.main()
