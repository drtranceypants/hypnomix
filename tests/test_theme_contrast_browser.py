"""Real-browser WCAG contrast gate across all 13 HypnoDAW themes and key views.

Verifies that no visible, enabled interactive text control (button, link, select, tab, menuitem)
with a solid background renders with unreadable contrast (< 3.0:1) in any of the 13 built-in
themes (Dark, Session Classic, Session Mid-Dark, Midnight, Forest, Crimson, Slate, Analog,
Psychedelic, Rainbow, Light, Paper, High-Contrast) across Arrange, Mixer, DJ, Looper, and Modular.

Playwright missing: skipped, except in the CI browser job (HX_BROWSER_JOB=1), where that is a failure.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REQUIRED = os.environ.get("HX_BROWSER_JOB") == "1"

THEMES = (
    "dark",
    "session-classic",
    "session-mid-dark",
    "midnight",
    "forest",
    "crimson",
    "slate",
    "analog",
    "psychedelic",
    "rainbow",
    "light",
    "paper",
    "high-contrast",
)
VIEWS = ("arrange", "mixer", "dj", "looper", "modular")


def _real_home() -> Path:
    real = os.environ.get("HX_TESTS_REAL_HOME")
    return Path(real) if real else Path.home()


def _point_playwright_at_real_cache() -> None:
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return
    home = _real_home()
    for c in (
        home / "Library" / "Caches" / "ms-playwright",
        home / ".cache" / "ms-playwright",
        Path(os.environ.get("LOCALAPPDATA", str(home))) / "ms-playwright",
    ):
        if c.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(c)
            return


try:
    _point_playwright_at_real_cache()
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except Exception:
    HAVE_PW = False
    sync_playwright = None

CONTRAST_JS = r"""
() => {
  function isVisible(el) {
    if (!el || el.hidden) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0.5 && r.height > 0.5;
  }
  function parseRGBA(str) {
    const m = str && str.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
    if (!m) return null;
    return [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10), m[4] !== undefined ? parseFloat(m[4]) : 1];
  }
  function hasGradientBg(el) {
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const cs = getComputedStyle(cur);
      if (cs.backgroundImage && cs.backgroundImage !== 'none') return true;
      const c = parseRGBA(cs.backgroundColor);
      if (c && c[3] >= 0.99) return false;
      cur = cur.parentElement;
    }
    return false;
  }
  function effectiveBg(el) {
    let cur = el;
    const layers = [];
    while (cur && cur.nodeType === 1) {
      const c = parseRGBA(getComputedStyle(cur).backgroundColor);
      if (c && c[3] > 0.01) {
        layers.push(c);
        if (c[3] >= 0.99) break;
      }
      cur = cur.parentElement;
    }
    let rgb = [18, 18, 22];
    for (let i = layers.length - 1; i >= 0; i--) {
      const [r, g, b, a] = layers[i];
      rgb = [
        Math.round(r * a + rgb[0] * (1 - a)),
        Math.round(g * a + rgb[1] * (1 - a)),
        Math.round(b * a + rgb[2] * (1 - a)),
      ];
    }
    return rgb;
  }
  function lum(rgb) {
    const [r, g, b] = rgb.map(v => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  function contrast(c1, c2) {
    const l1 = lum(c1), l2 = lum(c2);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  function desc(el) {
    const txt = (el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 28);
    return el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
      (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '') +
      (txt ? ` "${txt}"` : '');
  }

  const bad = [];
  for (const el of document.querySelectorAll('button, a, select, [role="tab"], [role="menuitem"]')) {
    if (!isVisible(el)) continue;
    const text = (el.innerText || '').trim();
    if (!text || el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
    if (hasGradientBg(el)) continue;
    const cs = getComputedStyle(el);
    const fg = parseRGBA(cs.color);
    if (!fg || fg[3] <= 0.5) continue;
    const bg = effectiveBg(el);
    const ratio = contrast(fg.slice(0, 3), bg);
    if (ratio < 3.0) {
      bad.push({ el: desc(el), ratio: Math.round(ratio * 100) / 100, fg: cs.color, bg: `rgb(${bg.join(',')})` });
    }
  }
  return bad;
}
"""

SWITCH_JS = r"""
async (v) => {
  const b = document.querySelector('#viewTabs button[data-view="' + v + '"]');
  if (b) b.click();
  const app = document.getElementById('app');
  for (let i = 0; i < 200 && app.dataset.view !== v; i++) await new Promise(r => setTimeout(r, 5));
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
}
"""


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class ThemeContrastBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not HAVE_PW:
            raise AssertionError("HX_BROWSER_JOB=1 but Playwright cannot be imported")
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.pw = sync_playwright().start()
        cls.browser = None
        for how in ({}, {"channel": "chrome"}):
            try:
                cls.browser = cls.pw.chromium.launch(headless=True, **how)
                break
            except Exception:
                pass
        if cls.browser is None:
            cls.pw.stop()
            cls.srv.close()
            if REQUIRED:
                raise AssertionError("No Chromium could start")
            raise unittest.SkipTest("No Chromium could start")

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.pw.stop()
        finally:
            cls.srv.close()

    def test_all_13_themes_have_readable_controls(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")
        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.setView && document.getElementById('app')", timeout=30000)
        page.wait_for_timeout(800)
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.wait_for_timeout(500)
        page.evaluate("document.documentElement.dataset.layoutMode = 'advanced'; if (window.HX && HX.emit) HX.emit('layoutMode');")
        page.wait_for_timeout(150)

        failures = []
        for th in THEMES:
            page.evaluate("(t) => { document.documentElement.dataset.theme = t; if (window.HX && HX.emit) HX.emit('theme'); }", th)
            page.wait_for_timeout(60)
            for v in VIEWS:
                page.evaluate(SWITCH_JS, v)
                bad = page.evaluate(CONTRAST_JS)
                if bad:
                    failures.append(f"{th}:{v} -> {bad[:3]}")
        self.assertEqual(failures, [], "Low-contrast controls found:\n" + "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
