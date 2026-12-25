"""Real-Browser E2E & Math Verification for Delay & Reverb BPM Calculator (v1.8.0)."""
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


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class TempoCalcBrowserTest(unittest.TestCase):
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

    def test_tempo_calc_end_to_end_and_math(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.tempoCalc", timeout=30000)
        page.evaluate("() => { if (HX.noEngineScreen && HX.noEngineScreen()) { const b = document.querySelector('#noEngDemo, #btnDemo'); if (b) b.click(); else HX.mode = 'demo'; } }")

        # 1. Open via Options menu and verify it syncs to real S.session.tempo (not hardcoded 120)
        page.evaluate("() => { if (HX.S && HX.S.session) HX.S.session.tempo = 136; }")
        page.click("#btnOptionsMenu")
        page.wait_for_selector("#btnOptTempoCalc", state="visible", timeout=5000)
        page.click("#btnOptTempoCalc")
        page.wait_for_selector("#hxTempoCalcDrawer:not([hidden])", state="visible", timeout=5000)
        self.assertEqual(page.locator("#hxTcBpm").input_value(), "136")

        # 2. Verify exact math at 120 BPM (1/4 = 500ms, dotted 1/4 = 750ms, triplet 1/4 = 333.33ms, 2x BPM = +12 st)
        math_res = page.evaluate("""() => {
          const tbl = HX.tempoCalc.calcDelayTable(120);
          const q = tbl.find(r => r.label === '1/4 Note');
          const sh = HX.tempoCalc.calcPitchShift(100, 200);
          return { q, sh };
        }""")
        self.assertAlmostEqual(math_res["q"]["straightMs"], 500.0, places=2)
        self.assertAlmostEqual(math_res["q"]["dottedMs"], 750.0, places=2)
        self.assertAlmostEqual(math_res["q"]["tripletMs"], 333.33, places=1)
        self.assertAlmostEqual(math_res["sh"]["semitones"], 12.0, places=3)

        # 3. Verify geometry inside viewport & zero clipped buttons
        geom = page.evaluate("""() => {
          const d = document.getElementById('hxTempoCalcDrawer');
          const r = d.getBoundingClientRect();
          const clipped = [];
          d.querySelectorAll('button').forEach(b => {
            if (b.offsetWidth > 0 && b.scrollWidth > b.clientWidth + 2) clipped.push(b.textContent.trim());
          });
          return { inBounds: r.right <= window.innerWidth && r.bottom <= window.innerHeight && r.width >= 400, clipped };
        }""")
        self.assertTrue(geom["inBounds"], f"Tempo Calc out of bounds: {geom}")
        self.assertEqual(geom["clipped"], [], f"Clipped buttons: {geom['clipped']}")

        # 4. Escape closes & Alt+Shift+KeyD reopens
        page.keyboard.press("Escape")
        page.wait_for_selector("#hxTempoCalcDrawer", state="hidden", timeout=3000)
        page.keyboard.press("Alt+Shift+KeyD")
        page.wait_for_selector("#hxTempoCalcDrawer:not([hidden])", state="visible", timeout=3000)

        self.assertEqual(errors, [], f"Console/page errors: {errors}")


if __name__ == "__main__":
    unittest.main()
