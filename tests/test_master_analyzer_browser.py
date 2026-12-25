"""Real-Browser E2E & Geometry Test for Master Analyzer & Loudness Studio (v1.8.0)."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REQUIRED = os.environ.get("HX_BROWSER_JOB") == "1"
# what the page itself saves when somebody says "Not now" to the tour (tour.js, KEY): anything else is not read
NO_OFFER = "localStorage.setItem('hx.tour', JSON.stringify({ offered: 'declined' }));"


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


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class MasterAnalyzerBrowserTest(unittest.TestCase):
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

    def test_master_analyzer_end_to_end_and_geometry(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.add_init_script(NO_OFFER)

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.masterAnalyzer", timeout=30000)
        page.evaluate("() => { if (HX.noEngineScreen && HX.noEngineScreen()) { const b = document.querySelector('#noEngDemo, #btnDemo'); if (b) b.click(); else HX.mode = 'demo'; } }")

        # 1. Open via Options menu
        page.click("#btnOptionsMenu")
        page.wait_for_selector("#btnOptMasterAnalyzer", state="visible", timeout=5000)
        page.click("#btnOptMasterAnalyzer")
        page.wait_for_selector("#hxMasterAnalyzerDrawer:not([hidden])", state="visible", timeout=5000)

        # 2. Verify viewport fit, non-zero canvases, and zero clipped buttons
        geom = page.evaluate("""() => {
          const d = document.getElementById('hxMasterAnalyzerDrawer');
          const r = d.getBoundingClientRect();
          const clipped = [];
          d.querySelectorAll('button').forEach(b => {
            if (b.offsetWidth > 0 && b.scrollWidth > b.clientWidth + 2) clipped.push(b.textContent.trim());
          });
          const canvases = ['#hxMaSpecCanvas', '#hxMaGonioCanvas', '#hxMaHistCanvas'].map(sel => {
            const c = document.querySelector(sel);
            return c ? { w: c.width, h: c.height } : null;
          });
          return { inBounds: r.right <= window.innerWidth && r.bottom <= window.innerHeight && r.width >= 500, clipped, canvases };
        }""")
        self.assertTrue(geom["inBounds"], f"Master Analyzer out of bounds: {geom}")
        self.assertEqual(geom["clipped"], [], f"Clipped buttons: {geom['clipped']}")
        for c in geom["canvases"]:
            self.assertIsNotNone(c)
            self.assertGreater(c["w"], 100)
            self.assertGreater(c["h"], 50)

        # 3. Switch tonal target curve, test Freeze & Reset
        page.select_option("#hxMaCurveSel", "edm")
        page.click("#hxMaFreezeBtn")
        self.assertEqual(page.locator("#hxMaFreezeBtn").inner_text().strip(), "Frozen")
        page.click("#hxMaFreezeBtn")
        self.assertEqual(page.locator("#hxMaFreezeBtn").inner_text().strip(), "Freeze")
        page.click("#hxMaResetBtn")

        # 4. Escape closes & Alt+Shift+KeyM reopens
        page.keyboard.press("Escape")
        page.wait_for_selector("#hxMasterAnalyzerDrawer", state="hidden", timeout=3000)
        page.keyboard.press("Alt+Shift+KeyM")
        page.wait_for_selector("#hxMasterAnalyzerDrawer:not([hidden])", state="visible", timeout=3000)

        self.assertEqual(errors, [], f"Console/page errors: {errors}")

    def test_escape_in_the_panel_closes_the_panel_and_does_not_answer_the_tour_offer(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.masterAnalyzer && HX.tour", timeout=30000)
        page.evaluate("() => { if (HX.noEngineScreen && HX.noEngineScreen()) { const b = document.querySelector('#noEngDemo, #btnDemo'); if (b) b.click(); else HX.mode = 'demo'; } }")
        page.evaluate("() => { const su = document.querySelector('#su'); if (su) su.remove(); HX.setupPending = false; if (!document.querySelector('.tour-offer')) HX.tour._core.showOffer(); }")
        page.wait_for_selector(".tour-offer", timeout=5000)
        page.evaluate("() => HX.masterAnalyzer.open()")
        page.focus("#hxMaResetBtn")
        page.keyboard.press("Escape")
        page.wait_for_selector("#hxMasterAnalyzerDrawer", state="hidden", timeout=3000)
        self.assertEqual(page.locator(".tour-offer").count(), 1, "Escape in the panel answered the offer of the tour")
        page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")
        page.keyboard.press("Escape")
        page.wait_for_selector(".tour-offer", state="detached", timeout=3000)


if __name__ == "__main__":
    unittest.main()
