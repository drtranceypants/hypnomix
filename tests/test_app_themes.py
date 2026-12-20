"""Tests for Multiple Themes (5) & Per-Theme Color Schemes (6) in Studio and the main app."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
APP_CSS = (DAW_DIR / "css" / "app.css").read_text(encoding="utf-8")
INDEX_HTML = (DAW_DIR / "index.html").read_text(encoding="utf-8")
THEMES_JS = DAW_DIR / "js" / "themes.js"
UI_PY = (ROOT / "hypnomix" / "app" / "ui.py").read_text(encoding="utf-8")

THEMES = ("dark", "midnight", "slate", "light", "paper")
SCHEMES = ("amber", "cyan", "emerald", "violet", "rose", "cobalt")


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


def _extract_vars(css: str, selector_pattern: str) -> dict[str, str]:
    m = re.search(selector_pattern + r"\s*\{([^}]+)\}", css, re.S)
    if not m:
        return {}
    return dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", m.group(1)))


class TestAppThemesCSS(unittest.TestCase):
    def test_all_5_themes_defined_in_daw_and_ui(self) -> None:
        for t in THEMES:
            self.assertIn(f'[data-theme="{t}"]', APP_CSS, f"missing theme {t} in app.css")
            self.assertIn(f":root[data-theme={t}]{{", UI_PY, f"missing theme {t} in ui.py")

    def test_all_6_schemes_defined_in_daw_and_ui(self) -> None:
        for s in SCHEMES:
            self.assertIn(f':root[data-scheme="{s}"]', APP_CSS, f"missing dark scheme {s} in app.css")
            self.assertIn(f'[data-theme="light"][data-scheme="{s}"]', APP_CSS, f"missing light scheme {s} in app.css")
            self.assertIn(f'[data-theme="paper"][data-scheme="{s}"]', APP_CSS, f"missing paper scheme {s} in app.css")
            self.assertIn(f":root[data-scheme={s}]{{", UI_PY, f"missing dark scheme {s} in ui.py")
            self.assertIn(f":root[data-theme=light][data-scheme={s}]", UI_PY, f"missing light scheme {s} in ui.py")
            self.assertIn(f":root[data-theme=paper][data-scheme={s}]", UI_PY, f"missing paper scheme {s} in ui.py")

            for pattern in (
                rf':root\[data-scheme="{s}"\]',
                rf':root\[data-theme="paper"\]\[data-scheme="{s}"\]',
            ):
                v = _extract_vars(APP_CSS, pattern)
                for tok in ("--acc", "--acc-dim", "--acc-bg", "--focus"):
                    self.assertIn(tok, v, f"{s} missing {tok} in app.css")

    def test_wcag_aa_contrast_all_5_themes_daw(self) -> None:
        patterns = {
            "dark": r':root,\s*\[data-theme="dark"\]',
            "midnight": r'\[data-theme="midnight"\]',
            "slate": r'\[data-theme="slate"\]',
            "light": r'\[data-theme="light"\]',
            "paper": r'\[data-theme="paper"\]',
        }
        for name, pat in patterns.items():
            v = _extract_vars(APP_CSS, pat)
            self.assertTrue(v, f"no vars found for {name}")
            # the accent is used as text too (selected items, values): it is held to AA like the text colours
            for tx in ("--tx0", "--tx1", "--tx2", "--tx3", "--acc"):
                for bg in ("--bg0", "--bg1", "--bg2", "--bg3"):
                    ratio = _contrast(v[tx], v[bg])
                    self.assertGreaterEqual(
                        ratio,
                        4.5,
                        f"DAW theme {name}: {tx} ({v[tx]}) on {bg} ({v[bg]}) contrast {ratio:.2f} < 4.5",
                    )

    def test_wcag_aa_contrast_all_5_themes_ui(self) -> None:
        for name in THEMES:
            v = _extract_vars(UI_PY, rf":root\[data-theme={name}\]")
            self.assertTrue(v, f"no vars found for ui.py theme {name}")
            for tx in ("--ink", "--mute"):
                for bg in ("--bg", "--card"):
                    ratio = _contrast(v[tx], v[bg])
                    self.assertGreaterEqual(
                        ratio,
                        4.5,
                        f"UI theme {name}: {tx} ({v[tx]}) on {bg} ({v[bg]}) contrast {ratio:.2f} < 4.5",
                    )

    def test_wcag_aa_accent_ink_contrast_all_6_schemes(self) -> None:
        for s in SCHEMES:
            for pat in (
                rf':root\[data-scheme="{s}"\]',
                rf':root\[data-theme="paper"\]\[data-scheme="{s}"\]',
            ):
                v = _extract_vars(APP_CSS, pat)
                ratio = _contrast(v["--acc-ink"], v["--acc"])
                self.assertGreaterEqual(
                    ratio,
                    4.5,
                    f"Scheme {s} ({pat}): --acc-ink ({v['--acc-ink']}) on --acc ({v['--acc']}) = {ratio:.2f} < 4.5",
                )

    def test_wiring_in_index_and_ui(self) -> None:
        self.assertIn('<script src="js/themes.js"></script>', INDEX_HTML)
        self.assertIn("hx_theme", INDEX_HTML)
        self.assertIn("hx_scheme", INDEX_HTML)
        self.assertIn('id="btnTheme"', UI_PY)
        self.assertIn("themePopover", UI_PY)
        self.assertIn("hx_theme", UI_PY)
        self.assertIn("hx_scheme", UI_PY)
        self.assertIn("addEventListener('storage'", UI_PY)
        self.assertIn("e.key === 'Escape'", UI_PY)


@unittest.skipUnless(shutil.which("node"), "node required for JS runtime tests")
class TestThemesJSRuntime(unittest.TestCase):
    def test_all_combinations_persistence_popover_and_storage_sync(self) -> None:
        harness = f"""
const fs = require('fs');
const store = Object.create(null);
const listeners = {{ doc: {{}}, win: {{}} }};
function makeEl(tag) {{
  const attrs = Object.create(null);
  const classes = new Set();
  const children = [];
  const el = {{
    tagName: tag.toUpperCase(),
    id: '',
    className: '',
    textContent: '',
    hidden: false,
    dataset: Object.create(null),
    style: Object.create(null),
    children,
    _listeners: Object.create(null),
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    getAttribute(k) {{ return attrs[k]; }},
    classList: {{
      toggle(c, on) {{ if (on) classes.add(c); else classes.delete(c); }},
      contains(c) {{ return classes.has(c); }},
    }},
    appendChild(c) {{ children.push(c); return c; }},
    addEventListener(ev, fn) {{ (el._listeners[ev] = el._listeners[ev] || []).push(fn); }},
    click() {{ (el._listeners.click || []).forEach(fn => fn({{ stopPropagation() {{}}, target: el }})); }},
    focus() {{ el._focused = true; }},
    contains(t) {{ return t === el || children.some(c => c.contains && c.contains(t)); }},
    getBoundingClientRect() {{ return {{ bottom: 40, right: 1200 }}; }},
    querySelectorAll(sel) {{
      const out = [];
      function walk(n) {{
        (n.children || []).forEach(c => {{
          if (sel === '[data-theme-pick]' && c.dataset.themePick) out.push(c);
          if (sel === '[data-scheme-pick]' && c.dataset.schemePick) out.push(c);
          walk(c);
        }});
      }}
      walk(el);
      return out;
    }},
  }};
  return el;
}}
const btnTheme = makeEl('button'); btnTheme.id = 'btnTheme';
const body = makeEl('body');
global.window = {{
  innerWidth: 1280,
  HX: {{ S: {{ ui: {{ theme: 'dark' }} }}, _emitted: [], emit(ev, v) {{ this._emitted.push([ev, v]); }} }},
  addEventListener(ev, fn) {{ (listeners.win[ev] = listeners.win[ev] || []).push(fn); }},
}};
global.HX = global.window.HX;
global.localStorage = {{
  getItem(k) {{ return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; }},
  setItem(k, v) {{ store[k] = String(v); }},
  removeItem(k) {{ delete store[k]; }},
}};
global.document = {{
  documentElement: {{ dataset: Object.create(null) }},
  body,
  createElement: makeEl,
  getElementById(id) {{ return id === 'btnTheme' ? btnTheme : null; }},
  addEventListener(ev, fn) {{ (listeners.doc[ev] = listeners.doc[ev] || []).push(fn); }},
}};

eval(fs.readFileSync({json.dumps(str(THEMES_JS))}, 'utf8'));

const HX = global.window.HX;
const results = {{ combos: 0 }};
for (const t of {json.dumps(list(THEMES))}) {{
  for (const s of {json.dumps(list(SCHEMES))}) {{
    HX.themes.setTheme(t);
    HX.themes.setScheme(s);
    if (document.documentElement.dataset.theme !== t) throw new Error('theme mismatch ' + t);
    if (document.documentElement.dataset.scheme !== s) throw new Error('scheme mismatch ' + s);
    if (store.hx_theme !== t) throw new Error('hx_theme not persisted ' + t);
    if (store.hx_scheme !== s) throw new Error('hx_scheme not persisted ' + s);
    results.combos++;
  }}
}}

// Backward compatibility: HX.setTheme & HX.toggleTheme
HX.setTheme('midnight');
results.compatSet = document.documentElement.dataset.theme;
HX.toggleTheme();
results.compatToggle = document.documentElement.dataset.theme;

// Popover toggle + Escape close
HX.themes.bindButton(btnTheme);
btnTheme.click();
const pop = body.children.find(c => c.id === 'themePopover');
results.popOpen = !!pop && !pop.hidden;
(listeners.doc.keydown || []).forEach(fn => fn({{ key: 'Escape', preventDefault() {{}}, stopPropagation() {{}} }}));
results.popClosedByEsc = !!pop && pop.hidden && !!btnTheme._focused;

// Cross-tab storage sync
(listeners.win.storage || []).forEach(fn => fn({{ key: 'hx_theme', newValue: 'paper' }}));
(listeners.win.storage || []).forEach(fn => fn({{ key: 'hx_scheme', newValue: 'cobalt' }}));
results.syncTheme = document.documentElement.dataset.theme;
results.syncScheme = document.documentElement.dataset.scheme;

console.log(JSON.stringify(results));
"""
        proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
        res = json.loads(proc.stdout.strip())
        self.assertEqual(res["combos"], 30)
        self.assertEqual(res["compatSet"], "midnight")
        self.assertEqual(res["compatToggle"], "light")
        self.assertTrue(res["popOpen"])
        self.assertTrue(res["popClosedByEsc"])
        self.assertEqual(res["syncTheme"], "paper")
        self.assertEqual(res["syncScheme"], "cobalt")


if __name__ == "__main__":
    unittest.main()
