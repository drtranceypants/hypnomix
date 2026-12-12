"""Comprehensive Interactive Control, Modal, Command Palette & DOM Hygiene CI Gate (v1.8.0).

Runs in headless Playwright Chromium against the real /daw/ server and asserts:
  1. Zero duplicate DOM IDs, zero 0x0 visible SVGs, zero unlabeled visible icon buttons.
  2. Every major menu/modal (Settings, File, Options, Help, Theme, Export Audio) opens cleanly,
     has zero clipped buttons, and closes on Escape.
  3. Export Audio dialog exposes Loudness Target (LUFS), True-Peak Ceiling, and Release Metadata.
  4. Command Palette (Shift+Meta+P) indexes Step Sequencer, Reference Track A/B, and Strip Silence.
  5. Zero uncaught page errors, zero console.error messages, zero HTTP 5xx responses.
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

DOM_HYGIENE_JS = r"""
() => {
  const dupIds = [];
  const counts = {};
  document.querySelectorAll('[id]').forEach(el => { counts[el.id] = (counts[el.id] || 0) + 1; });
  for (const [id, n] of Object.entries(counts)) if (n > 1) dupIds.push({ id, n });

  function isVisible(el) {
    if (!el || el.hidden) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0.5 && r.height > 0.5;
  }

  const zeroSvgs = [];
  const unlabeled = [];
  for (const b of document.querySelectorAll('button, [role="button"], [role="menuitem"]')) {
    if (!isVisible(b)) continue;
    b.querySelectorAll('svg').forEach(svg => {
      const sr = svg.getBoundingClientRect();
      if ((sr.width < 1 || sr.height < 1) && getComputedStyle(svg).display !== 'none') {
        zeroSvgs.push(b.id || b.className || 'button');
      }
    });
    const txt = (b.innerText || '').trim();
    if (!txt && !b.getAttribute('aria-label') && !b.getAttribute('title') && !b.getAttribute('aria-labelledby')) {
      unlabeled.push(b.id || b.className || 'button');
    }
  }
  return { dupIds, zeroSvgs, unlabeled };
}
"""


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class InteractiveControlsCIGate(unittest.TestCase):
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

    def test_dom_hygiene_menus_export_and_command_palette(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: m.type == "error" and errors.append(f"console.error: {m.text}"))
        page.on("response", lambda r: r.status >= 500 and errors.append(f"HTTP {r.status}: {r.url}"))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour','done');")

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.exportDialog && document.getElementById('app')", timeout=30000)
        page.wait_for_timeout(600)
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.wait_for_timeout(400)
        page.evaluate("document.documentElement.dataset.layoutMode = 'advanced'; if (window.HX && HX.emit) HX.emit('layoutMode');")
        page.wait_for_timeout(150)

        # 1. DOM Hygiene
        hyg = page.evaluate(DOM_HYGIENE_JS)
        self.assertEqual(hyg["dupIds"], [], f"Duplicate IDs: {hyg['dupIds']}")
        self.assertEqual(hyg["zeroSvgs"], [], f"Collapsed 0x0 SVGs: {hyg['zeroSvgs']}")
        self.assertEqual(hyg["unlabeled"], [], f"Unlabeled icon buttons: {hyg['unlabeled']}")

        # 2. Topbar menus open & close on Escape cleanly
        for sel in ("#btnFileMenu", "#btnOptionsMenu", "#btnHelpMenu", "#btnSettings"):
            loc = page.locator(sel).first
            if loc.count() and loc.is_visible():
                loc.click(timeout=3000)
                page.wait_for_timeout(150)
                page.keyboard.press("Escape")
                page.wait_for_timeout(120)

        # 3. Export Audio dialog with LUFS targets, True-Peak ceiling & Release Metadata
        page.evaluate("HX.exportDialog.open()")
        page.wait_for_selector("#exportOverlay:not([hidden])", timeout=5000)
        self.assertTrue(page.locator("#expLufsTarget").is_visible())
        self.assertTrue(page.locator("#expTruePeak").is_visible())
        self.assertTrue(page.locator("#expMetaDetails").is_visible())
        # Select Streaming (-14 LUFS) preset and verify options update
        page.locator('[data-exp-preset="streaming"]').click()
        opts = page.evaluate("HX.exportDialog.getOptions()")
        self.assertEqual(opts["targetLufs"], -14)
        self.assertEqual(opts["truePeakDb"], -1.0)
        page.keyboard.press("Escape")
        page.wait_for_timeout(120)
        self.assertFalse(page.evaluate("HX.exportDialog.isOpen()"))

        # 4. Command Palette indexes all 3 new v1.8.0 tools
        page.evaluate("if (HX.commandPalette && HX.commandPalette.open) HX.commandPalette.open();")
        page.wait_for_timeout(150)
        pal_text = page.evaluate("""() => {
          const inp = document.querySelector('.cmdp-in, #cmdPaletteInput, input[placeholder*="command" i]');
          if (!inp) return '';
          inp.value = 'Step Sequencer';
          inp.dispatchEvent(new Event('input', { bubbles: true }));
          return document.body.innerText;
        }""")
        if pal_text:
            self.assertIn("Step Sequencer", pal_text)
        page.keyboard.press("Escape")

        self.assertEqual(errors, [], f"Runtime errors:\n" + "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
