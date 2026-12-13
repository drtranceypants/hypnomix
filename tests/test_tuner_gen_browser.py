"""Real-Browser E2E & Pitch-DSP Verification for Chromatic Tuner & Signal Generator (v1.8.0)."""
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
class TunerGenBrowserTest(unittest.TestCase):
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

    def test_tuner_gen_end_to_end_and_pitch_math(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour','done');")

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.tunerGen", timeout=30000)
        page.evaluate("() => { if (HX.noEngineScreen && HX.noEngineScreen()) { const b = document.querySelector('#noEngDemo, #btnDemo'); if (b) b.click(); else HX.mode = 'demo'; } }")

        # 1. Open via Options menu
        page.click("#btnOptionsMenu")
        page.wait_for_selector("#btnOptTunerGen", state="visible", timeout=5000)
        page.click("#btnOptTunerGen")
        page.wait_for_selector("#hxTunerDrawer:not([hidden])", state="visible", timeout=5000)

        # 2. Verify geometry inside viewport & zero text clipping
        geom = page.evaluate("""() => {
          const d = document.getElementById('hxTunerDrawer');
          const r = d.getBoundingClientRect();
          const clipped = [];
          d.querySelectorAll('button').forEach(b => {
            if (b.offsetWidth > 0 && b.scrollWidth > b.clientWidth + 2) clipped.push(b.textContent.trim());
          });
          return { inBounds: r.right <= window.innerWidth && r.bottom <= window.innerHeight && r.width >= 320, clipped };
        }""")
        self.assertTrue(geom["inBounds"], f"Tuner drawer out of viewport bounds: {geom}")
        self.assertEqual(geom["clipped"], [], f"Clipped buttons in tuner drawer: {geom['clipped']}")

        # 3. Verify pitch math & autocorrelation detector on synthetic 440 Hz & 82.41 Hz (E2) sines
        dsp = page.evaluate("""() => {
          const tg = window.HX.tunerGen;
          const sr = 48000;
          const mkSine = (hz) => {
            const buf = new Float32Array(2048);
            for (let i = 0; i < buf.length; i++) buf[i] = 0.5 * Math.sin(2 * Math.PI * hz * i / sr);
            return buf;
          };
          const hz440 = tg.detectPitch(mkSine(440.0), sr);
          const info440 = tg.freqToNoteInfo(hz440, 440);
          const hzE2 = tg.detectPitch(mkSine(82.4069), sr);
          const infoE2 = tg.freqToNoteInfo(hzE2, 440);
          return { hz440, info440, hzE2, infoE2 };
        }""")
        self.assertAlmostEqual(dsp["hz440"], 440.0, delta=0.6)
        self.assertEqual(dsp["info440"]["note"], "A4")
        self.assertLessEqual(abs(dsp["info440"]["cents"]), 2)
        self.assertAlmostEqual(dsp["hzE2"], 82.41, delta=0.5)
        self.assertEqual(dsp["infoE2"]["note"], "E2")

        # 4. Switch tuning preset to Bass 4-string & verify strings render
        page.select_option("#hxTunerPreset", "bass4")
        strings = page.locator("#hxTunerStrings .hx-tuner-str-btn").all_inner_texts()
        self.assertEqual(strings, ["E1", "A1", "D2", "G2"])

        # 5. Start and stop generator tone
        page.click("#hxGenToggleBtn")
        self.assertIn("Stop", page.locator("#hxGenToggleBtn").inner_text())
        page.click("#hxGenToggleBtn")
        self.assertIn("Start", page.locator("#hxGenToggleBtn").inner_text())

        # 6. Escape closes drawer cleanly
        page.keyboard.press("Escape")
        page.wait_for_selector("#hxTunerDrawer", state="hidden", timeout=3000)

        # 7. Option+Shift+U shortcut reopens it
        page.keyboard.press("Alt+Shift+KeyU")
        page.wait_for_selector("#hxTunerDrawer:not([hidden])", state="visible", timeout=3000)

        self.assertEqual(errors, [], f"Console/page errors: {errors}")


if __name__ == "__main__":
    unittest.main()
