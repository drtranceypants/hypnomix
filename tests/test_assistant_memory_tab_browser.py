"""Real-browser check of the DAW Assistant's Memory & Tastes tab (2.1.2 ratchet).

On the real app server (isolated home), in Playwright's Chromium:
  1. a pending /learn proposal is shown under "Waiting for your OK", and Remember saves it as a note;
  2. a note typed with HTML in it is shown as text, never run;
  3. the × buttons carry an accessible name (not just "×");
  4. a refused forget is said in plain words (a toast), and the note stays;
  5. what you are typing survives a redraw of the tab.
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


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class TestAssistantMemoryTabBrowser(unittest.TestCase):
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

    def test_memory_tab_proposals_errors_names_and_draft(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_selector("#noEngine button", timeout=15000)
            page.locator("#noEngine button", has_text="demo song").click()
            page.wait_for_function("() => !!(window.HX && window.HX.api && window.HX.api.inApp && window.HX.setAssistantTab)",
                                   timeout=20000)
            # the first-run Welcome card sits over the Assistant's corner until it is closed (pinned in test_daw_a11y)
            if page.locator("#su-banner .su-b-x").count():
                page.locator("#su-banner .su-b-x").click()
            page.evaluate("""() => window.HX.api.post('/api/chat/memory',
                {action: 'propose', text: 'Always gain-stage before compressing', category: 'workflow', reason: 'said twice'})""")
            page.evaluate("() => window.HX.setAssistantTab('memory')")
            body = page.locator(".as-mem")
            prop = page.locator(".as-mem-prop", has_text="gain-stage")
            prop.wait_for(state="visible", timeout=10000)
            self.assertIn("Waiting for your OK", body.inner_text())
            # it begins at its top, not where the conversation stood (2.3.0)
            self.assertEqual(body.evaluate("(e) => e.parentElement.scrollTop"), 0)

            # with the chat at the bottom of the window the page has room to be read (it was a strip two lines high)
            page.evaluate("() => window.HX.chatDock.setMode('bottom')")
            page.wait_for_selector(".app.as-bottom-dock.as-card-asks", timeout=5000)
            page.wait_for_function("() => document.querySelector('.as-mem').parentElement.clientHeight >= 130", timeout=5000)
            page.evaluate("() => window.HX.chatDock.setMode('right')")

            # 1. Remember turns the proposal into a saved note
            prop.get_by_role("button", name="Remember: Always gain-stage before compressing", exact=True).click()
            page.wait_for_function("() => !document.querySelector('.as-mem-prop')", timeout=10000)
            page.locator(".as-mem", has_text="[workflow] Always gain-stage before compressing").wait_for(timeout=10000)

            # 2. HTML typed as a note is text, never run
            inp = page.get_by_role("textbox", name="A taste or preference to remember")
            inp.fill('<img src=x onerror="window.__hxXss=1">')
            inp.press("Enter")
            page.locator(".as-mem", has_text='<img src=x onerror="window.__hxXss=1">').wait_for(timeout=10000)
            self.assertIsNone(page.evaluate("() => window.__hxXss"))
            self.assertEqual(page.locator(".as-mem img").count(), 0)

            # 3. every × names what it removes
            forget = page.get_by_role("button", name="Forget: Always gain-stage before compressing", exact=True)
            self.assertEqual(forget.count(), 1)

            # 4. a refused forget is said in words, and the note stays
            def refuse(route):
                if route.request.method == "POST" and '"forget"' in (route.request.post_data or ""):
                    route.fulfill(status=500, content_type="application/json", body='{"error": "disk is full"}')
                else:
                    route.continue_()
            page.route("**/api/chat/memory", refuse)
            forget.click()
            page.locator("text=Could not forget it: disk is full").first.wait_for(timeout=5000)
            page.unroute("**/api/chat/memory")
            self.assertIn("Always gain-stage before compressing", body.inner_text())
            self.assertTrue(forget.is_enabled(), "after a refusal the button works again")

            # 5. a half-typed note survives a redraw
            inp = page.get_by_role("textbox", name="A taste or preference to remember")
            inp.fill("Half-typed idea")
            page.evaluate("() => window.HX.setAssistantTab('memory')")
            page.wait_for_function("() => { const i = document.querySelector('.as-mem input'); return i && !document.querySelector('.as-mem .msg.sys:not(:first-child)') && i.value; }",
                                   timeout=10000)
            self.assertEqual(page.get_by_role("textbox", name="A taste or preference to remember").input_value(),
                             "Half-typed idea")
            self.assertEqual(errors, [])
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
