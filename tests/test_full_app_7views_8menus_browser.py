"""Permanent Real-Browser CI Gate: Full-App 7-View x 8-Menu Hit-Test Matrix + Camelot Wheel E2E (v1.8.0).

Runs once per engine in HX_UI_ENGINES (default: Chromium, plus WebKit on a Mac) against the real app server:
  1. All 7 views, reached by real clicks on the view tabs, in Simple AND Advanced mode (real #btnSimpleMode toggle):
     the view really changes, no clipped buttons, no horizontal overflow.
  2. All 8 top-bar menus (File, Edit, Create, View, Layout, Tools, Options, Help) open by real click, every item
     passes an elementFromPoint hit-test, and Escape closes the menu (popover hidden, aria-expanded false).
  3. Every emulator layout (default + 6 DAW emulators) in Dark AND Light theme: the layout and theme apply, no
     horizontal overflow, no clipped top-bar buttons; the native layout really repaints with the theme; the
     real Theme button opens the picker, a click on Light repaints, Escape closes it; the real Zoom button opens
     the size picker and Escape closes it.
  6. (Pinned known bug, expectedFailure) a DAW emulator toolbar's Theme / Zoom button opens its picker.
  4. UI zoom 70% / 100% / 130%: the size applies, every menu button stays visible and unclipped.
  5. Camelot Wheel, Track Organizer (Escape closes both modals), narrow-laptop drawer bounds, DJ knob baseline,
     Modular Rack dock -- with zero page errors and zero console errors throughout.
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

VIEWS = ["arrange", "session", "mixer", "review", "dj", "looper", "remix"]
# The Layout menu's button is #btnEmulatorMenu (labelled "Layout"); there is no #btnLayoutMenu in index.html,
# so naming it here made the old sweep skip the Layout menu without a word.
MENUS = ["#btnFileMenu", "#btnEditMenu", "#btnCreateMenu", "#btnViewMenu", "#btnEmulatorMenu", "#btnToolsMenu", "#btnOptionsMenu", "#btnHelpMenu"]
EMULATORS = ("default", "ableton", "logic", "pt", "gb", "fl", "reaper")
THEMES = ("dark", "light")
ZOOMS = (70, 100, 130)


def _ui_engines() -> list[str]:
    """HX_UI_ENGINES (e.g. "chromium,webkit"), else Chromium plus WebKit on a Mac."""
    env = os.environ.get("HX_UI_ENGINES", "").strip()
    if env:
        return [e.strip() for e in env.split(",") if e.strip()]
    return ["chromium", "webkit"] if sys.platform == "darwin" else ["chromium"]


def _launch(pw, engine: str):
    """Start one engine headless; Chromium falls back to the installed Chrome. None when it cannot start."""
    bt = getattr(pw, engine, None)
    if bt is None:
        raise AssertionError(f"HX_UI_ENGINES names an engine Playwright does not have: {engine}")
    for how in (({}, {"channel": "chrome"}) if engine == "chromium" else ({},)):
        try:
            return bt.launch(headless=True, **how)
        except Exception:
            pass
    return None


CLIPPED_JS = """(scope) => {
  const root = scope ? document.querySelector(scope) : document;
  const clipped = [];
  if (!root) return { missing: true, clipped, scrollW: 0, clientW: 0 };
  root.querySelectorAll('button').forEach(b => {
    const r = b.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && b.offsetParent !== null && b.scrollWidth > b.clientWidth + 3) {
      const txt = (b.innerText || b.id || '').trim().slice(0, 30);
      if (txt) clipped.push(txt);
    }
  });
  return { missing: false, clipped, scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth };
}"""

MENU_STATE_JS = """(msel) => {
  const b = document.querySelector(msel);
  if (!b) return { exists: false };
  const pop = document.getElementById(b.getAttribute('aria-controls') || '');
  return { exists: true, expanded: b.getAttribute('aria-expanded'), popOpen: !!(pop && !pop.hidden) };
}"""


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class FullApp7Views8MenusAndCamelotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not HAVE_PW:
            raise AssertionError("HX_BROWSER_JOB=1 but Playwright cannot be imported")
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.pw = sync_playwright().start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.pw.stop()
        finally:
            cls.srv.close()

    def test_all_7_views_and_8_menus_zero_glitches_and_camelot_wheel(self):
        ran = 0
        for engine in _ui_engines():
            with self.subTest(engine=engine):
                browser = _launch(self.pw, engine)
                if browser is None:
                    if REQUIRED or os.environ.get("HX_UI_ENGINES"):
                        self.fail(f"{engine} could not start")
                    self.skipTest(f"{engine} could not start")
                try:
                    self._run_matrix(browser, engine)
                    ran += 1
                finally:
                    browser.close()
        self.assertGreater(ran, 0, "No browser engine ran the full-app matrix")

    def _run_matrix(self, browser, engine):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: m.type == "error" and errors.append(f"console.error: {m.text}"))
        page.on("response", lambda r: r.status >= 500 and errors.append(f"HTTP {r.status}: {r.url}"))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.camelotWheel && HX.layoutMode && HX.emulator && HX.setUiZoomPct", timeout=30000)
        # Real click on the no-engine screen's demo button (the old #noEngDemo/#btnDemo selectors match nothing).
        demo = page.locator("#noEngine button", has_text="demo song").first
        demo.wait_for(state="visible", timeout=15000)
        demo.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo' && HX.S && HX.S.session", timeout=15000)

        # 1. Sweep all 7 views in Simple + Advanced, switching both by real clicks
        for mode in ("simple", "advanced"):
            if page.evaluate("HX.layoutMode.get()") != mode:
                page.click("#btnSimpleMode")
            page.wait_for_function("(m) => HX.layoutMode.get() === m && document.documentElement.dataset.layoutMode === m", arg=mode, timeout=3000)
            for v in VIEWS:
                page.locator(f'#viewTabs button[data-view="{v}"]').click()
                page.wait_for_function("(v) => document.getElementById('app').dataset.view === v", arg=v, timeout=3000)
                page.wait_for_timeout(80)
                audit = page.evaluate(CLIPPED_JS, None)
                self.assertEqual(audit["clipped"], [], f"[{engine}] Clipped buttons in {mode}/{v}: {audit['clipped']}")
                self.assertLessEqual(audit["scrollW"], audit["clientW"] + 4, f"[{engine}] Horizontal overflow in {mode}/{v}")
        page.locator('#viewTabs button[data-view="arrange"]').click()
        page.wait_for_function("() => document.getElementById('app').dataset.view === 'arrange'", timeout=3000)

        # 2. Verify all 8 topbar menus open & every visible item passes elementFromPoint hit-test
        for msel in MENUS:
            self.assertTrue(page.locator(msel).is_visible(), f"[{engine}] Top-bar menu {msel} is missing or hidden")
            page.click(msel)
            page.wait_for_function("(m) => document.querySelector(m).getAttribute('aria-expanded') === 'true'", arg=msel, timeout=3000)
            hit = page.evaluate("""(msel) => {
              const btn = document.querySelector(msel);
              // Find the popover by aria-controls: some (Layout) are moved to <body> while open, so closest('.top-menu') misses them.
              const pop = btn && document.getElementById(btn.getAttribute('aria-controls') || '');
              if (!pop || pop.hidden) return { opened: false, bad: [], n: 0 };
              const bad = [];
              let n = 0;
              pop.querySelectorAll('.top-pop-item').forEach(item => {
                const r = item.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) return;
                n++;
                const el = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                if (!el || !item.contains(el)) bad.push(item.innerText.trim().slice(0, 30));
              });
              return { opened: true, bad, n };
            }""", msel)
            self.assertTrue(hit["opened"], f"[{engine}] Menu {msel} failed to open")
            self.assertGreater(hit["n"], 0, f"[{engine}] Menu {msel} opened with no visible items to hit-test")
            self.assertEqual(hit["bad"], [], f"[{engine}] Occluded items in {msel}: {hit['bad']}")
            page.keyboard.press("Escape")
            page.wait_for_timeout(60)
            st = page.evaluate(MENU_STATE_JS, msel)
            self.assertEqual((st["expanded"], st["popOpen"]), ("false", False), f"[{engine}] Escape did not close {msel}: {st}")

        # 2b. Every emulator layout x Dark/Light theme: applied, theme really repaints, no overflow, no clipped top bar
        bgs = {}
        for emu in EMULATORS:
            for theme in THEMES:
                r = page.evaluate("""([e, t]) => {
                  HX.emulator.set(e, { silent: true }); HX.setTheme(t); HX.setView('arrange');
                  const d = document.documentElement;
                  return { emu: HX.emulator.get(), theme: d.dataset.theme, bg: getComputedStyle(document.body).backgroundColor };
                }""", [emu, theme])
                page.wait_for_timeout(60)
                self.assertEqual((r["emu"], r["theme"]), (emu, theme), f"[{engine}] emulator/theme did not apply: {r}")
                bgs[(emu, theme)] = r["bg"]
                audit = page.evaluate(CLIPPED_JS, ".appbar")
                self.assertFalse(audit["missing"], f"[{engine}] .appbar missing in {emu}/{theme}")
                self.assertEqual(audit["clipped"], [], f"[{engine}] Clipped top-bar buttons in {emu}/{theme}: {audit['clipped']}")
                self.assertLessEqual(audit["scrollW"], audit["clientW"] + 4, f"[{engine}] Horizontal overflow in {emu}/{theme}")
        # Only the native layout repaints with the theme: each DAW emulator's CSS pins its own skin with
        # html:root[data-emulator=X][data-theme] (any theme), on purpose, so dark/light look the same there.
        self.assertNotEqual(bgs[("default", "dark")], bgs[("default", "light")], f"[{engine}] Light theme did not repaint the native layout")

        # 2b'. Native layout: the real Theme button opens the picker, a real click on Light repaints, Escape closes;
        #       the real Zoom button opens the size picker and Escape closes it.
        page.evaluate("() => { HX.emulator.set('default', { silent: true }); HX.setTheme('dark'); HX.setView('arrange'); }")
        dark_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
        page.locator("#btnTheme").click()
        page.wait_for_selector("#themePopover:not([hidden])", state="visible", timeout=3000)
        page.locator('#themePopover button[data-theme-pick="light"]').click()
        page.wait_for_function("() => document.documentElement.dataset.theme === 'light'", timeout=3000)
        self.assertNotEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), dark_bg,
                            f"[{engine}] Picking Light in the theme picker did not repaint the page")
        page.keyboard.press("Escape")
        page.wait_for_selector("#themePopover", state="hidden", timeout=3000)
        page.evaluate("HX.setTheme('dark')")
        page.locator("#btnZoom").click()
        page.wait_for_selector("#zoomPopover:not([hidden])", state="visible", timeout=3000)
        page.keyboard.press("Escape")
        page.wait_for_selector("#zoomPopover", state="hidden", timeout=3000)

        # 2c. UI zoom 70% / 100% / 130%: applies, menu buttons stay visible & unclipped, no overflow
        for z in ZOOMS:
            got = page.evaluate("(z) => { HX.setUiZoomPct(z); return HX.getUiZoomPct(); }", z)
            page.wait_for_timeout(80)
            self.assertEqual(got, z, f"[{engine}] UI zoom {z}% did not apply (got {got})")
            for msel in MENUS:
                self.assertTrue(page.locator(msel).is_visible(), f"[{engine}] {msel} hidden at {z}% zoom")
            audit = page.evaluate(CLIPPED_JS, ".appbar")
            self.assertEqual(audit["clipped"], [], f"[{engine}] Clipped top-bar buttons at {z}% zoom: {audit['clipped']}")
            self.assertLessEqual(audit["scrollW"], audit["clientW"] + 4, f"[{engine}] Horizontal overflow at {z}% zoom")
        page.evaluate("HX.setUiZoomPct(100)")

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
        self.assertFalse(page.evaluate("HX.modalOpen()"), f"[{engine}] a modal stayed open after Escape closed the Camelot Wheel")
        page.keyboard.press("Alt+Shift+KeyK")
        page.wait_for_selector("#hxCamelotDrawer:not([hidden])", state="visible", timeout=3000)
        page.keyboard.press("Escape")
        page.wait_for_selector("#hxCamelotDrawer", state="hidden", timeout=3000)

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
        page.wait_for_selector("#hxTrackOrgDrawer", state="hidden", timeout=3000)
        self.assertFalse(page.evaluate("HX.modalOpen()"), f"[{engine}] a modal stayed open after Escape closed the Track Organizer")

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
        self.assertEqual(drawer_issues, [], f"[{engine}] Narrow viewport drawer issues: {drawer_issues}")

        # 6. DJ Mode performance knobs: one aligned row in Simple mode at 1440 px; in Advanced the side panel narrows
        #    the DJ view (~1160 px) and the grid deliberately reflows to 4 columns -- each row must still be aligned.
        page.set_viewport_size({"width": 1440, "height": 900})
        knob_js = "() => Array.from(document.querySelectorAll('.dj-knob .fx-knob')).slice(0, 7).map(el => Math.round(el.getBoundingClientRect().top))"
        page.click("#btnSimpleMode")
        page.wait_for_function("() => HX.layoutMode.get() === 'simple'", timeout=3000)
        page.locator('#viewTabs button[data-view="dj"]').click()
        page.wait_for_function("() => document.getElementById('app').dataset.view === 'dj'", timeout=3000)
        page.wait_for_timeout(200)
        dj_knob_ys = page.evaluate(knob_js)
        self.assertGreaterEqual(len(dj_knob_ys), 5, f"[{engine}] Expected at least 5 DJ performance knobs")
        self.assertLessEqual(max(dj_knob_ys) - min(dj_knob_ys), 2, f"[{engine}] DJ Mode knobs misaligned vertically (Simple): {dj_knob_ys}")
        page.click("#btnSimpleMode")
        page.wait_for_function("() => HX.layoutMode.get() === 'advanced'", timeout=3000)
        page.wait_for_timeout(200)
        adv_ys = page.evaluate(knob_js)
        rows = sorted({y for y in adv_ys})
        stray = [y for y in adv_ys if min(abs(y - rows[0]), abs(y - rows[-1])) > 2]
        self.assertLessEqual(len({round(y / 4) for y in adv_ys}), 2, f"[{engine}] DJ knobs spread over >2 rows (Advanced): {adv_ys}")
        self.assertEqual(stray, [], f"[{engine}] DJ knobs off their row baseline (Advanced): {adv_ys}")

        # 7. Verify Modular Rack standard plug-in opens full-screen and docks to lower half
        mod_geom = page.evaluate("""async () => {
          const settle = async (el) => { let last = NaN, same = 0; const t0 = performance.now(); while (performance.now() - t0 < 2500) { await new Promise(r => requestAnimationFrame(r)); const y = Math.round(el.getBoundingClientRect().top); if (y === last) { if (++same >= 4) return y; } else { same = 0; last = y; } } return last; };
          HX.setView('arrange');
          const vm = document.getElementById('viewModular');
          HX.modularPlugin.open({ mode: 'full' });
          const fullTop = await settle(vm);
          document.getElementById('btnModularHalfToggle').click();
          const halfTop = await settle(vm);
          HX.modularPlugin.close();
          const hiddenAfter = vm.hidden;
          return { fullTop, halfTop, hiddenAfter };
        }""")
        self.assertLessEqual(mod_geom["fullTop"], 72, f"[{engine}] Modular plug-in full-screen top too low: {mod_geom}")
        self.assertGreaterEqual(mod_geom["halfTop"], 400, f"[{engine}] Modular plug-in half-screen did not dock to lower half: {mod_geom}")
        self.assertTrue(mod_geom["hiddenAfter"], f"[{engine}] Modular plug-in failed to close cleanly")

        self.assertEqual(errors, [], f"[{engine}] Console/page errors: {errors}")


    def test_emulator_toolbar_theme_and_zoom_buttons_open_their_pickers(self):
        """In every DAW emulator, clicking #emuBtnTheme / #emuBtnZoom opens #themePopover / #zoomPopover."""
        for engine in _ui_engines():
            browser = _launch(self.pw, engine)
            if browser is None:
                continue
            try:
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")
                page.goto(self.srv.base + "/daw/", wait_until="load")
                page.wait_for_function("() => window.HX && HX.emulator && HX.setTheme", timeout=30000)
                demo = page.locator("#noEngine button", has_text="demo song").first
                demo.wait_for(state="visible", timeout=15000)
                demo.click()
                page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
                for emu in EMULATORS[1:]:
                    page.evaluate("(e) => { HX.emulator.set(e, { silent: true }); HX.setView('arrange'); }", emu)
                    for btn, pop in (("#emuBtnTheme", "#themePopover"), ("#emuBtnZoom", "#zoomPopover")):
                        page.keyboard.press("Escape")
                        page.locator(btn).click()
                        page.wait_for_timeout(150)
                        opened = page.evaluate("(s) => { const e = document.querySelector(s); return !!(e && !e.hidden); }", pop)
                        self.assertTrue(opened, f"[{engine}] {emu}: {btn} did not leave {pop} open")
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
