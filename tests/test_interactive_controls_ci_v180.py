"""Comprehensive Interactive Control, Modal, Command Palette & DOM Hygiene CI Gate (v1.8.0).

Runs in headless Playwright against the real /daw/ server, once per engine in HX_UI_ENGINES (default: Chromium,
plus WebKit on a Mac), and asserts:
  1. Zero duplicate DOM IDs, zero 0x0 visible SVGs, zero unlabeled visible icon buttons -- in Simple AND Advanced
     mode, switched by a real click on #btnSimpleMode.
  2. Every top-bar menu (File, Edit, Create, View, Layout, Tools, Options, Help) and the Settings overlay opens on a
     real click and closes on Escape (aria-expanded false, popover hidden, HX.modalOpen() false).
  3. Export Audio dialog (opened by real clicks: quick-export button, File > Export Audio) exposes Loudness Target (LUFS), True-Peak Ceiling, and Release Metadata.
  4. Command Palette indexes Step Sequencer, Reference Track A/B, Strip Silence and the other v1.8.0 tools, and
     Escape closes it.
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

TOP_MENUS = ("#btnFileMenu", "#btnEditMenu", "#btnCreateMenu", "#btnViewMenu", "#btnEmulatorMenu",
             "#btnToolsMenu", "#btnOptionsMenu", "#btnHelpMenu")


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

    @classmethod
    def tearDownClass(cls):
        try:
            cls.pw.stop()
        finally:
            cls.srv.close()

    def test_dom_hygiene_menus_export_and_command_palette(self):
        ran = 0
        for engine in _ui_engines():
            with self.subTest(engine=engine):
                browser = _launch(self.pw, engine)
                if browser is None:
                    if REQUIRED or os.environ.get("HX_UI_ENGINES"):
                        self.fail(f"{engine} could not start")
                    self.skipTest(f"{engine} could not start")
                try:
                    self._run_gate(browser, engine)
                    ran += 1
                finally:
                    browser.close()
        self.assertGreater(ran, 0, "No browser engine ran the interactive-controls gate")

    def _run_gate(self, browser, engine):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: m.type == "error" and errors.append(f"console.error: {m.text}"))
        page.on("response", lambda r: r.status >= 500 and errors.append(f"HTTP {r.status}: {r.url}"))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")

        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.exportDialog && HX.layoutMode && document.getElementById('app')", timeout=30000)
        demo = page.locator("#noEngine button", has_text="demo song").first
        demo.wait_for(state="visible", timeout=15000)
        demo.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo' && HX.S && HX.S.session", timeout=15000)
        # 1. DOM Hygiene in Simple, then Advanced (switched by a real click on the Simple/Advanced toggle)
        for mode in ("simple", "advanced"):
            if page.evaluate("HX.layoutMode.get()") != mode:
                page.click("#btnSimpleMode")
            page.wait_for_function("(m) => HX.layoutMode.get() === m && document.documentElement.dataset.layoutMode === m", arg=mode, timeout=3000)
            page.wait_for_timeout(150)
            hyg = page.evaluate(DOM_HYGIENE_JS)
            self.assertEqual(hyg["dupIds"], [], f"[{engine}/{mode}] Duplicate IDs: {hyg['dupIds']}")
            self.assertEqual(hyg["zeroSvgs"], [], f"[{engine}/{mode}] Collapsed 0x0 SVGs: {hyg['zeroSvgs']}")
            self.assertEqual(hyg["unlabeled"], [], f"[{engine}/{mode}] Unlabeled icon buttons: {hyg['unlabeled']}")

        # 2. Every top-bar menu opens on a real click and Escape closes it (no silent skips: each must be visible)
        menu_state = """(m) => { const b = document.querySelector(m); const pop = document.getElementById(b.getAttribute('aria-controls') || '');
          return { expanded: b.getAttribute('aria-expanded'), popOpen: !!(pop && !pop.hidden), modal: HX.modalOpen() }; }"""
        for sel in TOP_MENUS:
            loc = page.locator(sel).first
            self.assertTrue(loc.is_visible(), f"[{engine}] {sel} is missing or hidden")
            loc.click(timeout=3000)
            page.wait_for_timeout(100)
            st = page.evaluate(menu_state, sel)
            self.assertEqual((st["expanded"], st["popOpen"]), ("true", True), f"[{engine}] {sel} did not open: {st}")
            page.keyboard.press("Escape")
            page.wait_for_timeout(100)
            st = page.evaluate(menu_state, sel)
            self.assertEqual((st["expanded"], st["popOpen"]), ("false", False), f"[{engine}] Escape did not close {sel}: {st}")
        # Settings overlay: real click opens it, Escape closes it
        page.locator("#btnSettings").click(timeout=3000)
        page.wait_for_selector("#settingsOverlay:not([hidden])", state="visible", timeout=3000)
        self.assertTrue(page.evaluate("HX.modalOpen()"), f"[{engine}] HX.modalOpen() must be true while Settings is open")
        page.keyboard.press("Escape")
        page.wait_for_selector("#settingsOverlay", state="hidden", timeout=3000)
        self.assertFalse(page.evaluate("HX.modalOpen()"), f"[{engine}] a modal stayed open after Escape closed Settings")

        # 3. Export Audio dialog with LUFS targets, True-Peak ceiling & Release Metadata
        #    Opened for real: File menu -> "Export Audio / Stems..." (#btnExport); first, the quick-export button
        #    opens and Escape closes it.
        page.locator("#btnQuickExport").click()
        page.wait_for_selector("#exportOverlay:not([hidden])", timeout=5000)
        page.keyboard.press("Escape")
        page.wait_for_selector("#exportOverlay", state="hidden", timeout=3000)
        page.locator("#btnFileMenu").click()
        page.locator("#btnExport").click()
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

        # 4. Command Palette indexes all new v1.8.0 studio tools (strictly non-vacuous)
        page.evaluate("HX.commandPalette.open('')")
        page.wait_for_selector("#cmdPaletteInput", timeout=5000)
        for query in (
            "Step Sequencer",
            "Reference Track",
            "Strip Silence",
            "Mix Snapshots",
            "Frequency & EQ",
            "Monitor Translation",
            "BPM Speed Trainer",
        ):
            page.fill("#cmdPaletteInput", query)
            page.wait_for_timeout(80)
            res_text = page.locator("#cmdPaletteOverlay .cmdp-list").inner_text()
            self.assertIn(query, res_text, f"[{engine}] Command Palette did not return '{query}'")
        page.keyboard.press("Escape")
        page.wait_for_selector("#cmdPaletteOverlay", state="hidden", timeout=3000)
        self.assertFalse(page.evaluate("HX.modalOpen()"), f"[{engine}] a modal stayed open after Escape closed the Command Palette")

        # 5. WKWebView-safe HX.promptDialog E2E (Enter resolves value, Escape resolves null, HX.modalOpen true)
        page.evaluate("() => { window.__p1 = HX.promptDialog({ title: 'Test Prompt', defaultValue: '12' }); }")
        page.wait_for_selector("#hxPromptDialogInput", state="visible", timeout=3000)
        self.assertTrue(page.evaluate("HX.modalOpen()"), "HX.modalOpen() must be true while promptDialog is open")
        page.fill("#hxPromptDialogInput", "42")
        page.click("#hxPromptDialogOk")
        self.assertEqual(page.evaluate("() => window.__p1"), "42")

        page.evaluate("() => { window.__p2 = HX.promptDialog({ title: 'Cancel Test', defaultValue: '99' }); }")
        page.wait_for_selector("#hxPromptDialogInput", state="visible", timeout=3000)
        page.keyboard.press("Escape")
        self.assertIsNone(page.evaluate("() => window.__p2"))

        # 6. Monitor Translation & Mono Check E2E
        page.evaluate("HX.monitorTranslate.open()")
        page.wait_for_selector("#hxMonitorTranslate:not([hidden])", timeout=3000)
        page.click('#hxMonitorTranslate button[data-profile="phone"]')
        self.assertIn("Mono playback", page.locator("#hxMonitorTranslate .hx-mt-tips").inner_text())
        self.assertTrue(page.evaluate("HX.cueMon.getState().mono"), "Phone profile should engage Mono sum")
        page.click('#hxMonitorTranslate button[data-profile="studio"]')
        self.assertFalse(page.evaluate("HX.cueMon.getState().mono"), "Studio profile should restore Stereo")
        page.evaluate("HX.monitorTranslate.close()")
        self.assertTrue(page.locator("#hxMonitorTranslate").is_hidden())

        # 7. BPM Speed Trainer preserves original songBpm across close/reopen
        orig_bpm = page.evaluate("() => Number((HX.S && HX.S.session && HX.S.session.tempo) || 120)")
        page.evaluate("HX.speedTrainer.open()")
        page.wait_for_selector("#hxSpeedTrainerDrawer:not([hidden])", timeout=3000)
        page.locator("#hxSpeedTrainerDrawer button", has_text="50%").click()
        page.wait_for_timeout(80)
        page.evaluate("HX.speedTrainer.close()")
        page.evaluate("HX.speedTrainer.open()")
        page.click("#hxStRestoreBtn")
        page.wait_for_timeout(80)
        restored_bpm = page.evaluate("() => Number((HX.S && HX.S.session && HX.S.session.tempo) || 0)")
        self.assertAlmostEqual(restored_bpm, orig_bpm, places=1)
        page.evaluate("HX.speedTrainer.close()")

        self.assertFalse(page.evaluate("HX.modalOpen()"), f"[{engine}] a modal was left open at the end of the gate")
        self.assertEqual(errors, [], f"[{engine}] Runtime errors:\n" + "\n".join(errors))


if __name__ == "__main__":
    unittest.main()
