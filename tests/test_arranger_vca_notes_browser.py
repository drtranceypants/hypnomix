"""Real-browser E2E tests for Arrangement Sections Track, VCA Faders, and Mix Notes (v1.8.0)."""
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
class ArrangerVcaNotesBrowserTest(unittest.TestCase):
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

    def test_arranger_sections_vca_faders_and_mix_notes(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.arrangeSections && HX.vcaGang && HX.mixNotes", timeout=30000)
        page.wait_for_timeout(500)
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.wait_for_timeout(300)

        # 1. Arrangement Sections Track
        page.evaluate("HX.arrangeSections.open()")
        page.wait_for_selector("#arrangeSectionsDrawer:not([hidden])", timeout=5000)
        page.select_option("#hxSecTemplate", "edm")
        first_two = page.evaluate("HX.arrangeSections.getState().sections.slice(0,2).map(s => s.name)")
        self.assertEqual(first_two, ["DJ Intro", "Breakdown"])
        page.locator("#hxSecMoveRight").click()
        swapped = page.evaluate("HX.arrangeSections.getState().sections.slice(0,2).map(s => s.name)")
        self.assertEqual(swapped, ["Breakdown", "DJ Intro"])
        n_before = page.evaluate("HX.arrangeSections.getState().sections.length")
        page.locator("#hxSecDupBtn").click()
        self.assertEqual(page.evaluate("HX.arrangeSections.getState().sections.length"), n_before + 1)
        page.keyboard.press("Escape")
        self.assertFalse(page.evaluate("HX.arrangeSections.isOpen()"))

        # 2. VCA Faders & Gain Staging (verify slider does NOT destroy DOM mid-drag)
        page.evaluate("HX.vcaGang.open()")
        page.wait_for_selector("#vcaGangDrawer:not([hidden])", timeout=5000)
        page.locator("#hxVcaAutoBtn").click()
        same_slider = page.evaluate("""() => {
          const el = document.getElementById('hxVcaSlider_vca1');
          el.value = '-3';
          el.dispatchEvent(new Event('input', { bubbles: true }));
          return document.getElementById('hxVcaSlider_vca1') === el;
        }""")
        self.assertTrue(same_slider)
        self.assertEqual(page.locator("#hxVcaDb_vca1").inner_text(), "-3.0 dB")
        page.keyboard.press("Escape")
        self.assertFalse(page.evaluate("HX.vcaGang.isOpen()"))

        # 3. Mix Notes & Timestamped Markers
        page.evaluate("HX.mixNotes.open()")
        page.wait_for_selector("#mixNotesDrawer:not([hidden])", timeout=5000)
        page.fill("#hxNotesInput", "De-ess chorus vocal at 7 kHz")
        page.locator("#hxNotesAddBtn").click()
        self.assertIn("De-ess chorus vocal", page.locator("#hxNotesList").inner_text())
        page.keyboard.press("Escape")
        self.assertFalse(page.evaluate("HX.mixNotes.isOpen()"))

        # 4. Track Freeze & Flatten Manager
        page.evaluate("HX.trackFreeze.open()")
        page.wait_for_selector("#trackFreezeDrawer:not([hidden])", timeout=5000)
        first_btn = page.locator("#trackFreezeDrawer [data-frz-toggle]").first
        first_btn.click()
        page.wait_for_timeout(120)
        self.assertIn("1/", page.locator(".hx-frz-title").inner_text())
        page.locator("#hxFrzUnfreezeAll").click()
        page.wait_for_timeout(120)
        self.assertIn("0/", page.locator(".hx-frz-title").inner_text())
        page.keyboard.press("Escape")
        self.assertFalse(page.evaluate("HX.trackFreeze.isOpen()"))

        self.assertEqual(errors, [], f"Runtime errors: {errors}")

    def test_timeline_highlight_right_click_section_and_scene(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.arrangeSections && HX.createSceneFromRange", timeout=30000)
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.click("#viewTabs button[data-view='arrange']")
        page.wait_for_timeout(150)

        page.evaluate("() => { HX.S.ui.timeSel = { start: 16, end: 32, trackIds: [] }; }")
        before_scenes = page.evaluate("() => (HX.S.scenes || []).length")
        box = page.locator(".arr-lanes").first.bounding_box()
        self.assertIsNotNone(box)
        page.mouse.click(box["x"] + box["width"] * 0.4, box["y"] + 120, button="right")
        page.wait_for_selector(".hx-ctx-menu button:has-text('Create & Name Song Section')", state="visible", timeout=5000)
        page.click(".hx-ctx-menu button:has-text('Create & Name Song Section')")
        page.wait_for_selector("#hxRangeSecDlg", state="visible", timeout=5000)
        page.locator("#hxRangeSecDlg button", has_text="Pre-Chorus").wait_for(state="visible", timeout=5000)
        page.locator("#hxRangeSecDlg button", has_text="Post-Chorus").click()
        self.assertEqual(page.locator("#hxRangeSecName").input_value(), "Post-Chorus")
        page.locator("#hxRangeSecDlg button", has_text="Drop").click()
        page.click("#hxRangeSecConfirm")
        page.wait_for_selector("#hxRangeSecOverlay", state="hidden", timeout=3000)
        res = page.evaluate("""() => ({
          scenes: (HX.S.scenes || []).map(s => s.name),
          sections: HX.arrangeSections.getState().sections.map(s => s.name),
        })""")
        self.assertEqual(len(res["scenes"]), before_scenes + 1)
        self.assertEqual(res["scenes"][-1], "Drop")
        self.assertIn("Drop", res["sections"])
        self.assertEqual(errors, [], f"Runtime errors: {errors}")

    def test_mix_snapshots_store_recall_and_undo(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        p = ctx.new_page()
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.on("console", lambda m: m.type == "error" and errors.append(m.text))
        p.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")

        p.goto(self.srv.base + "/daw/", wait_until="load")
        p.wait_for_function("() => window.HX && HX.mixSnapshots", timeout=30000)
        p.locator("#noEngine button", has_text="demo song").first.click()
        p.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)

        p.evaluate("() => window.HX.mixSnapshots.open()")
        p.wait_for_selector("#hxMixSnaps:not([hidden])", timeout=5000)

        # Capture baseline fader on t1 into Snapshot A
        t1_orig = p.evaluate("() => window.HX.track('t1').faderDb")
        p.click('#hxMixSnaps button[data-action="store-A"]')
        p.wait_for_selector('#hxMixSnaps button[data-action="recall-A"]:not([disabled])', timeout=5000)

        # Change t1 fader to -6.0 dB and store into Snapshot B
        p.evaluate("() => window.HX.edit({ trackId: 't1', param: 'fader' }, -6.0, 'Drop vocal')")
        p.click('#hxMixSnaps button[data-action="store-B"]')
        p.wait_for_selector('#hxMixSnaps button[data-action="recall-B"]:not([disabled])', timeout=5000)
        self.assertAlmostEqual(p.evaluate("() => window.HX.track('t1').faderDb"), -6.0, places=2)

        # Recall Snapshot A -> t1 fader returns to t1_orig
        p.click('#hxMixSnaps button[data-action="recall-A"]')
        p.wait_for_timeout(120)
        self.assertAlmostEqual(p.evaluate("() => window.HX.track('t1').faderDb"), t1_orig, places=2)

        # Undo (HX.undo) -> t1 fader returns to -6.0
        p.evaluate("() => window.HX.undo()")
        p.wait_for_timeout(120)
        self.assertAlmostEqual(p.evaluate("() => window.HX.track('t1').faderDb"), -6.0, places=2)

        # Close cleanly
        p.evaluate("() => window.HX.mixSnapshots.close()")
        self.assertTrue(p.locator("#hxMixSnaps").is_hidden())

        # Also test Interactive Frequency & EQ Guide (⌥⇧E)
        p.evaluate("() => window.HX.eqGuide.open()")
        p.wait_for_selector("#hxEqGuide:not([hidden])", timeout=5000)
        self.assertEqual(p.locator("#hxEqGuide .hx-eqg-band").count(), 7)
        p.locator("#hxEqGuide button.hx-eqg-tab", has_text="Vocals").click()
        self.assertIn("HPF: 85–110 Hz", p.locator("#hxEqGuide .hx-eqg-tips").inner_text())
        p.click('#hxEqGuide button[data-action="audition-presence"]')
        p.wait_for_timeout(80)
        self.assertEqual(p.evaluate("() => window.HX.eqGuide.state.playingBandId"), "presence")
        p.evaluate("() => window.HX.eqGuide.close()")
        self.assertIsNone(p.evaluate("() => window.HX.eqGuide.state.playingBandId"))
        self.assertTrue(p.locator("#hxEqGuide").is_hidden())
        self.assertEqual(errors, [], f"Runtime errors: {errors}")


if __name__ == "__main__":
    unittest.main()
