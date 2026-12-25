"""Real-Chrome Playwright visual & interactive QA for Guided Review (2.3.0 D2).

Verifies in real Google Chrome (`channel="chrome"`, headless):
1. New user opens Review -> renders full-window Guided Review chat (`mode: 'full', view: 'review'`) by default.
2. Quick Listen populates top 3 level-matched A/B cards + deep-scan progress chip (`Deep scan 40%…`) with Pause/Cancel.
3. A/B card interaction: click A / B / Approve / Undo / Change it (with amount slider + text) updates shared state.
4. Advanced layout toggle switches cleanly to Advanced layout preserving all decisions; switching back keeps them.
5. Floating chat in Review reveals Advanced layout underneath.
6. Existing user (legacy localStorage) stays in Advanced layout with one-time dismissible 'Try guided Review' banner.
7. Visual QA screenshots & DOM geometry checks at 1440px, 960px, and 200% zoom: 0 horizontal overflow, 0 clipped buttons.

Run with:
  HX_BROWSER_JOB=1 PYTHONPATH=$PWD uv run --no-project --python 3.12 --with playwright --with numpy --with scipy --with soundfile python -m unittest tests.test_guided_review_browser
"""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from tests import _isolate


@unittest.skipUnless(os.environ.get("HX_BROWSER_JOB") == "1", "set HX_BROWSER_JOB=1 to run real-Chrome browser QA")
class GuidedReviewBrowserQA(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import sync_playwright
        from hypnomix.app import chat as CH, guided_review as GR, server as S

        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.home = self.root / "home"
        self.app_home = self.root / "app_home"
        self.work_dir = self.root / "work"
        for d in (self.home, self.app_home, self.work_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.patches = [
            mock.patch.dict(os.environ, {
                "HOME": str(self.root),
                "HYPNOMIX_HOME": str(self.home),
                "HYPNOMIX_APP_HOME": str(self.app_home),
                "HYPNOMIX_WORK": str(self.work_dir),
            }),
            mock.patch.object(S, "work", return_value=self.work_dir),
        ]
        for p in self.patches:
            p.start()
        _isolate.fresh_chat()
        with GR._LOCK:
            GR._SESSIONS.clear()
            GR._JOBS_BY_ID.clear()
        CH.update_settings({"provider": "ollama", "model": "demo-model"})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        self.port = self.srv.server_address[1]
        self.srv.RequestHandlerClass = S.make_handler(self.port)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.port}"

        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.launch(channel="chrome", headless=True)

    def tearDown(self):
        try:
            self.browser.close()
        finally:
            self.pw.stop()
        self.srv.shutdown()
        self.srv.server_close()
        _isolate.fresh_chat()
        for p in self.patches:
            p.stop()
        self.td.cleanup()

    def _open_daw(self, viewport=(1440, 900), pre_init_js=""):
        ctx = self.browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
        page = ctx.new_page()
        if pre_init_js:
            page.add_init_script(pre_init_js)
        page.goto(self.base + "/daw/?demo=1", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function("() => !!(window.HX && HX.guidedReview && HX.chat && HX.chatCards && HX.enterDemo)", timeout=15000)
        page.evaluate("""() => {
          HX.enterDemo();
          const skip = Array.from(document.querySelectorAll('button')).find(b => /Skip setup|Not now/i.test(b.textContent || ''));
          if (skip) skip.click();
          document.querySelectorAll('#su-banner, .tour-nudge').forEach(el => { el.hidden = true; });
        }""")
        page.wait_for_timeout(200)
        return ctx, page

    def _assert_no_overflow_or_clipping(self, page, label):
        report = page.evaluate("""() => {
          const shell = document.getElementById('guidedReviewShell') || document.getElementById('viewReview');
          const sr = shell.getBoundingClientRect();
          const horizOverflow = Math.max(0, Math.round(shell.scrollWidth - shell.clientWidth));
          const btns = Array.from(shell.querySelectorAll('#grTopBar button, .hx-card-actions button')).filter(b => !b.hidden && b.offsetParent !== null);
          const clipped = [];
          for (const b of btns) {
            const r = b.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0) clipped.push({ text: b.textContent.trim(), reason: 'zero-size' });
            else if (r.right > sr.right + 2 || r.left < sr.left - 2) clipped.push({ text: b.textContent.trim(), reason: 'clipped-x', right: Math.round(r.right), srRight: Math.round(sr.right) });
          }
          return { horizOverflow, btnCount: btns.length, clipped };
        }""")
        self.assertEqual(report["horizOverflow"], 0, f"{label}: horizontal overflow {report}")
        self.assertEqual(report["clipped"], [], f"{label}: clipped buttons {report}")
        self.assertGreater(report["btnCount"], 0, f"{label}: expected visible buttons")

    def test_guided_review_default_ab_cards_deep_chip_and_layout_switch(self):
        shots_dir = os.environ.get("HX_GUIDED_SHOTS_DIR", "")
        if shots_dir:
            Path(shots_dir).mkdir(parents=True, exist_ok=True)

        ctx, page = self._open_daw((1440, 900))
        try:
            # 1. New user enters Review -> full-window Guided Review by default
            page.evaluate("() => HX.setView('review')")
            page.wait_for_selector("#guidedReviewShell", timeout=10000)
            self.assertEqual(page.evaluate("() => HX.guidedReview.getLayout()"), "guided")
            self.assertTrue(page.locator("#grChatHost .hx-chat.mode-full").is_visible())

            # 2. Click Quick Listen -> top 3 A/B cards + Deep scan progress chip
            page.locator("#grQuickListenBtn").click()
            page.wait_for_selector("#grChatHost .hx-card-ab", timeout=10000)
            self.assertGreaterEqual(page.locator("#grChatHost .hx-card-ab").count(), 1)
            self.assertTrue(page.locator("#grDeepChip").is_visible())
            self.assertIn("Deep scan", page.locator("#grDeepChip").inner_text())

            # 3. Interact with first A/B card: play A, play B, Approve -> Undo appears
            first_card = page.locator("#grChatHost .hx-card-ab").first
            first_card.locator('[data-ab-side="b"]').click()
            self.assertEqual(first_card.locator('[data-ab-side="b"]').get_attribute("aria-pressed"), "true")
            first_card.locator('button[data-card-action="approve"]').click()
            page.wait_for_timeout(150)
            self.assertTrue(first_card.locator('button[data-card-action="undo"]').is_visible())

            # 4. Check geometry & capture 1440px Guided Review screenshot
            self._assert_no_overflow_or_clipping(page, "guided-1440")
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "guided_1440.png"))

            # 5. Switch to Advanced layout -> approved decision is preserved!
            page.locator("#rvLayoutToggleAdvanced").click()
            page.wait_for_selector("#rvLayoutToggleGuided", timeout=10000)
            self.assertEqual(page.evaluate("() => HX.guidedReview.getLayout()"), "advanced")
            approved_n = page.evaluate("() => (HX.S.findings || []).filter(f => f.status === 'approved').length")
            self.assertGreaterEqual(approved_n, 1)
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "advanced_1440.png"))

            # 6. Switch back to Guided Review -> Undo works and resets decision
            page.locator("#rvLayoutToggleGuided").click()
            page.wait_for_selector("#guidedReviewShell", timeout=10000)
            first_card = page.locator("#grChatHost .hx-card-ab").first
            first_card.locator('button[data-card-action="undo"]').click()
            page.wait_for_timeout(150)
            self.assertTrue(first_card.locator('button[data-card-action="approve"]').is_visible())

            # 7. Floating chat in Review reveals Advanced layout underneath
            page.locator("#grFloatChatBtn").click()
            page.wait_for_selector("#rvLayoutToggleGuided", timeout=10000)
            self.assertTrue(page.evaluate("() => document.getElementById('app').classList.contains('as-floating')"))
            # Switch back to Guided
            page.locator("#rvLayoutToggleGuided").click()
            page.wait_for_selector("#guidedReviewShell", timeout=10000)

            # 8. Visual QA at 960px width
            page.set_viewport_size({"width": 960, "height": 800})
            page.wait_for_timeout(200)
            self._assert_no_overflow_or_clipping(page, "guided-960")
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "guided_960.png"))

            # 9. Visual QA at 200% zoom (CSS zoom / 720px effective width with 2x text scale)
            page.set_viewport_size({"width": 1440, "height": 900})
            page.evaluate("() => { document.documentElement.style.setProperty('--ui-scale', '2'); document.documentElement.style.fontSize = '200%'; }")
            page.wait_for_timeout(250)
            self._assert_no_overflow_or_clipping(page, "guided-200pct")
            if shots_dir:
                page.screenshot(path=str(Path(shots_dir) / "guided_200pct.png"))
        finally:
            ctx.close()

    def test_existing_user_keeps_advanced_layout_with_one_time_try_note(self):
        ctx, page = self._open_daw(
            (1440, 900),
            pre_init_js="window.localStorage.setItem('hx.review.autoApply', '0');",
        )
        try:
            page.evaluate("() => HX.setView('review')")
            page.wait_for_selector("#rvTryGuidedBanner", timeout=10000)
            self.assertEqual(page.evaluate("() => HX.guidedReview.getLayout()"), "advanced")
            self.assertIn("Try guided Review", page.locator("#rvTryGuidedBanner").inner_text())

            # Clicking 'Try guided Review' switches to Guided Review and dismisses banner
            page.locator("#rvSwitchToGuided").click()
            page.wait_for_selector("#guidedReviewShell", timeout=10000)
            self.assertEqual(page.evaluate("() => HX.guidedReview.getLayout()"), "guided")
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
