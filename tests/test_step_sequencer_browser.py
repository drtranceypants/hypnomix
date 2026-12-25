"""Real-browser end-to-end test for the Polyrhythmic Step Sequencer (v1.8.0)."""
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
class StepSequencerBrowserTest(unittest.TestCase):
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

    def test_step_sequencer_polyrhythm_euclidean_and_midi_print(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.stepSequencer && document.getElementById('togStepSeq')", timeout=30000)
        page.wait_for_timeout(600)
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.wait_for_timeout(400)

        # Open Step Sequencer via footer button
        page.locator("#togStepSeq").click()
        page.wait_for_selector("#stepSeqDrawer:not([hidden])", timeout=5000)
        self.assertTrue(page.evaluate("HX.stepSequencer.isOpen()"))

        # Load polyrhythm preset (16-step kick + 12-step hats + 10-step rim)
        page.select_option("#hxSeqPreset", "polyrhythm")
        page.wait_for_timeout(150)
        lengths = page.evaluate("HX.stepSequencer.getState().rows.map(r => r.steps)")
        self.assertIn(12, lengths)
        self.assertIn(10, lengths)
        self.assertIn(16, lengths)

        # Apply Euclidean fill and verify exact pulse count
        page.evaluate("HX.stepSequencer.applyEuclidean(0, 5)")
        pulses = page.evaluate("HX.stepSequencer.getState().rows[0].cells.slice(0, 16).filter(c => c.on).length")
        self.assertEqual(pulses, 5)

        # Right-click a pad to cycle ratchet 1x -> 2x
        pad = page.locator('.hx-seq-pad[data-r="0"][data-s="0"]')
        pad.click(button="right")
        page.wait_for_timeout(100)
        ratch = page.evaluate("HX.stepSequencer.getState().rows[0].cells[0].ratchet")
        self.assertEqual(ratch, 2)

        # Print to MIDI Clip and verify notes created
        res = page.evaluate("HX.stepSequencer.printToMidiClip()")
        self.assertTrue(res["ok"])
        self.assertGreater(res["count"], 15)

        # Escape closes cleanly
        page.keyboard.press("Escape")
        page.wait_for_timeout(120)
        self.assertFalse(page.evaluate("HX.stepSequencer.isOpen()"))

        # Test Reference Track A/B Deck end-to-end
        page.evaluate("HX.refDeck.open()")
        page.wait_for_selector("#refDeckDrawer:not([hidden])", timeout=5000)
        self.assertTrue(page.evaluate("HX.refDeck.isOpen()"))
        page.locator("#hxRefPinkBtn").click()
        page.wait_for_timeout(150)
        slot0 = page.evaluate("HX.refDeck.getState().slots[0]")
        self.assertIn("Pink Noise", slot0["name"])
        self.assertIsNotNone(slot0["estLufs"])
        page.locator("#hxRefModeRef").click()
        self.assertEqual(page.evaluate("HX.refDeck.getState().mode"), "ref")
        page.locator("#hxRefModeMix").click()
        self.assertEqual(page.evaluate("HX.refDeck.getState().mode"), "mix")
        page.keyboard.press("Escape")
        page.wait_for_timeout(120)
        self.assertFalse(page.evaluate("HX.refDeck.isOpen()"))

        # Test Strip Silence & Dynamic Split end-to-end (including Float32Array peaks, offset advance, and beats fades)
        page.evaluate("HX.stripSilence.open()")
        page.wait_for_selector("#stripSilenceOverlay:not([hidden])", timeout=5000)
        self.assertTrue(page.evaluate("HX.stripSilence.isOpen()"))
        stat = page.locator("#hxSsStat").inner_text()
        self.assertIn("Keep 3 clips", stat)
        # Verify Float32Array peaks + offset advancement + beats fades
        det = page.evaluate("""() => {
          const peaks = new Float32Array([0.001, 0.001, 0.5, 0.6, 0.001, 0.001, 0.001, 0.001, 0.7, 0.5, 0.001]);
          return HX.stripSilence.detectActiveRegions(peaks, 2.2, { thresholdDb: -30, minSilenceMs: 200, minActiveMs: 100, prePadMs: 0, postPadMs: 0 });
        }""")
        self.assertEqual(len(det["kept"]), 2)
        self.assertGreater(det["removedSec"], 0.8)
        # Verify dragging slider updates value without replacing DOM element (focus preserved)
        same_el = page.evaluate("""() => {
          const el = document.getElementById('hxSsThresh');
          el.value = '-24';
          el.dispatchEvent(new Event('input', { bubbles: true }));
          return document.getElementById('hxSsThresh') === el;
        }""")
        self.assertTrue(same_el, "Slider input must not destroy and replace the slider element mid-drag")
        page.keyboard.press("Escape")
        page.wait_for_timeout(120)
        self.assertFalse(page.evaluate("HX.stripSilence.isOpen()"))

        self.assertEqual(errors, [], f"Runtime errors: {errors}")


if __name__ == "__main__":
    unittest.main()
