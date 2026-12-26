"""Real-browser check of Share with bandmates (Share & Mobile Collab) in the DAW.

On the real app server (isolated home), in Playwright's Chromium: a Studio Wi-Fi link is made, a bandmate leaves a note
and the page is loaded again. The panel shows the same link, its QR code and the note, not an empty form."""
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
class CollabPanelBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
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
    def tearDownClass(cls) -> None:
        for obj, meth in ((getattr(cls, "browser", None), "close"), (getattr(cls, "pw", None), "stop"), (getattr(cls, "srv", None), "close")):
            if obj is not None:
                try:
                    getattr(obj, meth)()
                except Exception:
                    pass

    def test_the_link_is_still_there_after_the_page_is_loaded_again(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.HX && HX.collab && HX.S && HX.S.session && HX.S.session.name", timeout=30000)
            page.evaluate("() => { HX.collab.open(); }")
            made = page.evaluate("async () => { await HX.collab.shareNow({ mode: 'lan', withoutSound: true, hostNote: 'Bar 5' }); return HX.collab.getState(); }")
            self.assertTrue(made["mobileUrl"], made["lastError"])
            sid = made["sessionId"]
            page.evaluate("""(id) => fetch(`/api/daw/collab/sessions/${id}/comments`, { method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Hypnomix': window.HX_TOKEN },
                body: JSON.stringify({ author: 'Mia', text: 'Louder here', timeSec: 3 }) }).then((r) => r.json())""", sid)
            page.close()
            page = ctx.new_page()
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.HX && HX.collab && HX.S && HX.S.session && HX.S.session.name", timeout=30000)
            page.evaluate("() => { HX.collab.open(); }")
            page.wait_for_selector("#hxCollabQr .hx-collab-url", timeout=8000)
            self.assertEqual(page.evaluate("HX.collab.getState().mobileUrl"), made["mobileUrl"])
            self.assertEqual(page.locator("#hxCollabQr svg").count(), 1)
            self.assertIn("Louder here", page.locator("#hxCollabComments").inner_text())
            self.assertEqual(page.locator("#hxCollabHostNote").input_value(), "Bar 5")
        finally:
            ctx.close()

    def test_the_panel_lets_go_of_the_link_when_another_song_is_opened(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.HX && HX.collab && HX.S && HX.S.session && HX.S.session.name", timeout=30000)
            page.evaluate("() => { HX.S.session.name = 'River'; HX.collab.open(); }")
            sid = page.evaluate("""async () => { await HX.collab.shareNow({ mode: 'lan', withoutSound: true, hostNote: 'Bar 5' });
                HX.emit('session'); return HX.collab.getState().sessionId; }""")
            self.assertTrue(sid, "the same song read again keeps its link")
            page.evaluate("() => { HX.S.session.name = 'Hills'; HX.emit('session'); }")
            self.assertEqual(page.evaluate("HX.collab.getState().sessionId"), "")
            self.assertEqual(page.evaluate("HX.collab.getState().mobileUrl"), "")
            page.evaluate("() => { HX.S.session.name = 'River'; HX.collab.close(); HX.collab.open(); }")
            page.wait_for_function("(id) => HX.collab.getState().sessionId === id", arg=sid, timeout=8000)
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
