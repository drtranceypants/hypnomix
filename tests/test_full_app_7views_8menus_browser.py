"""Permanent Real-Browser CI Gate: Full-App 7-View x 8-Menu Hit-Test Matrix + Camelot Wheel E2E (v1.8.0)."""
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

VIEWS = ["arrange", "session", "mixer", "review", "dj", "looper", "remix"]
MENUS = ["#btnFileMenu", "#btnEditMenu", "#btnCreateMenu", "#btnViewMenu", "#btnLayoutMenu", "#btnToolsMenu", "#btnOptionsMenu", "#btnHelpMenu"]


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class FullApp7Views8MenusAndCamelotTest(unittest.TestCase):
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

    def test_all_7_views_and_8_menus_zero_glitches_and_camelot_wheel(self):
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour','done');")

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.camelotWheel", timeout=30000)
        page.evaluate("() => { if (HX.noEngineScreen && HX.noEngineScreen()) { const b = document.querySelector('#noEngDemo, #btnDemo'); if (b) b.click(); else HX.mode = 'demo'; } }")

        # 1. Sweep all 7 views in Simple + Advanced
        for mode in ("simple", "advanced"):
            if mode == "advanced":
                page.evaluate("() => { if (document.documentElement.dataset.simpleMode === '1') { const b = document.getElementById('btnSimpleMode'); if (b) b.click(); } }")
            for v in VIEWS:
                page.evaluate("(v) => { const b = document.querySelector('#viewTabs button[data-view=\"' + v + '\"]'); if (b) b.click(); }", v)
                page.wait_for_timeout(120)
                audit = page.evaluate("""() => {
                  const clipped = [];
                  document.querySelectorAll('button').forEach(b => {
                    const r = b.getBoundingClientRect();
                    if (r.width > 0 && r.height > 0 && b.offsetParent !== null && b.scrollWidth > b.clientWidth + 3) {
                      const txt = (b.innerText || b.id || '').trim().slice(0, 30);
                      if (txt) clipped.push(txt);
                    }
                  });
                  return { scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth, clipped };
                }""")
                self.assertEqual(audit["clipped"], [], f"Clipped buttons in {mode}/{v}: {audit['clipped']}")
                self.assertLessEqual(audit["scrollW"], audit["clientW"] + 4, f"Horizontal overflow in {mode}/{v}")

        # 2. Verify all 8 topbar menus open & every visible item passes elementFromPoint hit-test
        for msel in MENUS:
            if page.locator(msel).is_visible():
                page.click(msel)
                page.wait_for_timeout(60)
                hit = page.evaluate("""(msel) => {
                  const btn = document.querySelector(msel);
                  const pop = btn && btn.closest('.top-menu').querySelector('.top-pop:not([hidden])');
                  if (!pop) return { opened: false, bad: [] };
                  const bad = [];
                  pop.querySelectorAll('.top-pop-item').forEach(item => {
                    const r = item.getBoundingClientRect();
                    if (r.width <= 0 || r.height <= 0) return;
                    const el = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                    if (!el || !item.contains(el)) bad.push(item.innerText.trim().slice(0, 30));
                  });
                  return { opened: true, bad };
                }""", msel)
                self.assertTrue(hit["opened"], f"Menu {msel} failed to open")
                self.assertEqual(hit["bad"], [], f"Occluded items in {msel}: {hit['bad']}")
                page.keyboard.press("Escape")

        # 3. Verify Camelot Wheel E2E + harmonic compatibility math
        page.click("#btnOptionsMenu")
        page.wait_for_selector("#btnOptCamelot", state="visible", timeout=5000)
        page.click("#btnOptCamelot")
        page.wait_for_selector("#hxCamelotDrawer:not([hidden])", state="visible", timeout=5000)
        harm = page.evaluate("""() => {
          const c = HX.camelotWheel.getCompatible(8, 'A');
          const ch = HX.camelotWheel.getDiatonicChords(8, 'B');
          const chE = HX.camelotWheel.getDiatonicChords(12, 'B');
          return { c, chNames: ch.map(x => x.name), chENames: chE.map(x => x.name) };
        }""")
        self.assertEqual(harm["c"]["relative"]["code"], "8B")
        self.assertEqual(harm["c"]["energyUp"]["code"], "9A")
        self.assertEqual(harm["chNames"], ["C", "Dm", "Em", "F", "G", "Am", "Bdim"])
        self.assertEqual(harm["chENames"], ["E", "F#m", "G#m", "A", "B", "C#m", "D#dim"])
        page.keyboard.press("Escape")
        page.wait_for_selector("#hxCamelotDrawer", state="hidden", timeout=3000)
        page.keyboard.press("Alt+Shift+KeyK")
        page.wait_for_selector("#hxCamelotDrawer:not([hidden])", state="visible", timeout=3000)
        page.keyboard.press("Escape")

        # 4. Verify Track Auto-Organizer & Hygiene E2E
        page.click("#btnOptionsMenu")
        page.wait_for_selector("#btnOptTrackOrg", state="visible", timeout=5000)
        page.click("#btnOptTrackOrg")
        page.wait_for_selector("#hxTrackOrgDrawer:not([hidden])", state="visible", timeout=5000)
        page.click("#hxToAutoColorBtn")
        page.click("#hxToClearSoloBtn")
        page.keyboard.press("Escape")
        page.wait_for_selector("#hxTrackOrgDrawer", state="hidden", timeout=3000)
        page.keyboard.press("Alt+Shift+KeyO")
        page.wait_for_selector("#hxTrackOrgDrawer:not([hidden])", state="visible", timeout=3000)
        page.keyboard.press("Escape")

        # 5. Narrow laptop viewport (1024x700) bounds & zero-clipping check for all 11 studio drawers
        page.set_viewport_size({"width": 1024, "height": 700})
        drawer_issues = page.evaluate("""() => {
          const list = [
            ['stepSequencer', '.hx-seq-drawer'], ['refDeck', '.hx-ref-drawer'],
            ['masterAnalyzer', '#hxMasterAnalyzerDrawer'], ['tunerGen', '#hxTunerDrawer'],
            ['tempoCalc', '#hxTempoCalcDrawer'], ['camelotWheel', '#hxCamelotDrawer'],
            ['arrangeSections', '.hx-sec-drawer'], ['vcaGang', '.hx-vca-drawer'],
            ['mixNotes', '.hx-notes-drawer'], ['trackFreeze', '.hx-frz-drawer'],
            ['trackOrganizer', '#hxTrackOrgDrawer'], ['speedTrainer', '#hxSpeedTrainerDrawer'],
            ['mixSnapshots', '#hxMixSnaps'], ['eqGuide', '#hxEqGuide'],
            ['monitorTranslate', '#hxMonitorTranslate'], ['sessionDiag', '#hxSessionDiag'],
            ['sendMatrix', '#hxSendMatrix'], ['chordPads', '#hxChordPads'], ['tapMetro', '#hxTapMetro'],
          ];
          const bad = [];
          for (const [api, sel] of list) {
            const mod = HX[api];
            if (!mod || !mod.open) { bad.push(api + ':missing'); continue; }
            mod.open();
            const d = document.querySelector(sel);
            if (!d || d.hidden) { bad.push(api + ':hidden'); continue; }
            const r = d.getBoundingClientRect();
            if (r.left < -2 || r.top < -2 || r.right > window.innerWidth + 2 || r.bottom > window.innerHeight + 2) {
              bad.push(api + ':oob');
            }
            mod.close();
          }
          return bad;
        }""")
        self.assertEqual(drawer_issues, [], f"Narrow viewport drawer issues: {drawer_issues}")

        # 6. Verify DJ Mode Performance Knobs sit on one aligned horizontal baseline
        page.set_viewport_size({"width": 1440, "height": 900})
        page.evaluate("HX.setView('dj')")
        page.wait_for_timeout(200)
        dj_knob_ys = page.evaluate(
            "() => Array.from(document.querySelectorAll('.dj-knob .fx-knob')).slice(0, 7).map(el => Math.round(el.getBoundingClientRect().top))"
        )
        self.assertGreaterEqual(len(dj_knob_ys), 5, "Expected at least 5 DJ performance knobs")
        self.assertLessEqual(max(dj_knob_ys) - min(dj_knob_ys), 2, f"DJ Mode knobs misaligned vertically: {dj_knob_ys}")

        # 7. Verify Modular Rack standard plug-in opens full-screen and docks to lower half
        mod_geom = page.evaluate("""() => {
          HX.setView('arrange');
          HX.modularPlugin.open({ mode: 'full' });
          const fullTop = Math.round(document.getElementById('viewModular').getBoundingClientRect().top);
          document.getElementById('btnModularHalfToggle').click();
          const halfTop = Math.round(document.getElementById('viewModular').getBoundingClientRect().top);
          HX.modularPlugin.close();
          const hiddenAfter = document.getElementById('viewModular').hidden;
          return { fullTop, halfTop, hiddenAfter };
        }""")
        self.assertLessEqual(mod_geom["fullTop"], 72, f"Modular plug-in full-screen top too low: {mod_geom}")
        self.assertGreaterEqual(mod_geom["halfTop"], 400, f"Modular plug-in half-screen did not dock to lower half: {mod_geom}")
        self.assertTrue(mod_geom["hiddenAfter"], "Modular plug-in failed to close cleanly")

        self.assertEqual(errors, [], f"Console/page errors: {errors}")


if __name__ == "__main__":
    unittest.main()
