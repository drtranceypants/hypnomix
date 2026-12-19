"""Real-browser check of the AI Chat device page's action cards (the page Live opens inside the device).

The app's API is answered by Playwright routes (no app server), so this runs in a few seconds. It pins what the
v2.1.0 critic round found and fixed:
  * after an app restart (no `auto_from_item`), old cards in the saved conversation never run by themselves, even in
    "Auto-Apply All"; they show "Not applied" with an Apply button;
  * a click on Apply sends `approved_by_user: true`; the automatic path never does;
  * when the app refuses an automatic action (it needs the person's OK), the card offers Apply instead;
  * card titles and statuses show real text, not HTML entities like "&middot;" (they were escaped twice);
  * cards use plain action names and Live's pan wording (10R), with no stack of blank lines between them.
Playwright missing: skipped, except in the CI browser job (HX_BROWSER_JOB=1), where that is a failure.
"""
from __future__ import annotations

import json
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
except Exception:  # pragma: no cover - depends on the machine
    HAVE_PW = False
    sync_playwright = None

PAGE_URL = "http://hx.test/m4l-chat"
ASSIST = (
    "Here you go.\n```live-action\n"
    + json.dumps({"action": "set_track_volume", "track": "Bass", "db": -12, "label": "Bass down 12 dB"})
    + "\n```\n```live-action\n"
    + json.dumps({"action": "set_track_pan", "track": "Bass", "pan": 0.2})
    + "\n```"
)


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class ChatDeviceCardsBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not HAVE_PW:
            raise AssertionError("HX_BROWSER_JOB=1 but Playwright cannot be imported")
        from hypnomix.app import chat as CH
        from hypnomix.app import m4l_chat_ui as M

        cls.M = M
        cls.html = M.render_m4l_chat_html("tok", nonce="n1")
        st = CH.state(0)
        cls.settings = st.get("settings") or {}
        cls.usage = st.get("usage") or {}
        cls.pw = sync_playwright().start()
        cls.browsers = []
        for name, how in (("chromium", {}), ("chromium", {"channel": "chrome"}), ("webkit", {})):
            if any(n == name for n, _ in cls.browsers):
                continue
            if name == "webkit" and sys.platform != "darwin":
                continue
            try:
                cls.browsers.append((name, getattr(cls.pw, name).launch(headless=True, **how)))
            except Exception:
                pass
        if not cls.browsers:
            cls.pw.stop()
            raise AssertionError("Playwright is installed but no browser could be launched (run: python -m playwright install chromium)")

    @classmethod
    def tearDownClass(cls):
        for _, b in cls.browsers:
            b.close()
        cls.pw.stop()

    def _run(self, browser, autonomy, auto_from, refuse=False):
        M = self.M
        posts, errors = [], []
        page = browser.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))

        def chat_state(route):
            first = "since=0" in route.request.url
            items = [{"kind": "user", "text": "bass please"}, {"kind": "assistant", "text": ASSIST}] if first else []
            route.fulfill(json={"total": 2, "busy": False, "items": items, "settings": self.settings, "usage": self.usage})

        def m4l_state(route):
            route.fulfill(json={
                "connected": True, "engine_stopped": True, "autonomy": autonomy,
                "autonomy_modes": [{"id": "ask_all"}, {"id": "ask_destructive"}, {"id": "never_ask"}],
                "live_set": {"track_count": 1, "tempo": 120.0, "tracks": [{"name": "Bass", "volume_display": "0.0 dB"}]},
                "conversation_id": "c1", "auto_from_item": auto_from, "safe_actions": sorted(M.SAFE_ACTIONS),
                "decided": {}, "acks": {},
            })

        def action(route):
            body = json.loads(route.request.post_data or "{}")
            posts.append(body)
            if refuse and body.get("approved_by_user") is not True:
                route.fulfill(json={"ok": False, "needs_approval": True, "error": M.NEEDS_OK_MESSAGE})
                return
            route.fulfill(json={"ok": True, "seq": len(posts)})

        # Playwright tries the most recently added route first: the catch-all goes in first.
        page.route("**/api/**", lambda r: r.fulfill(json={"ok": True}))
        page.route("**/api/chat/state*", chat_state)
        page.route("**/api/m4l/state*", m4l_state)
        page.route("**/api/m4l/action", action)
        page.route(PAGE_URL, lambda r: r.fulfill(body=self.html, content_type="text/html"))
        page.goto(PAGE_URL)
        page.wait_for_selector(".live-card", timeout=10000)
        page.wait_for_timeout(1500)
        auto = list(posts)
        out = {
            "cards": page.locator(".live-card").count(),
            "auto": auto,
            "apply_buttons": page.locator("[data-live-ok]").count(),
            "titles": [t.strip() for t in page.locator(".live-card-title").all_inner_texts()],
            "body": page.locator("body").inner_text(),
            "bubble": page.locator(".live-card").first.evaluate("e => e.parentElement.innerHTML"),
        }
        if out["apply_buttons"]:
            page.locator("[data-live-ok]").first.click()
            page.wait_for_timeout(600)
            out["clicked"] = posts[len(auto):]
        out["status"] = [t.strip() for t in page.locator(".card-status").all_inner_texts()]
        out["errors"] = errors
        page.close()
        return out

    def test_old_cards_never_auto_run_and_apply_sends_approval(self):
        for name, b in self.browsers:
            with self.subTest(browser=name):
                r = self._run(b, "never_ask", None)
                self.assertEqual(r["errors"], [])
                self.assertEqual(r["cards"], 2)
                self.assertEqual(r["auto"], [], "an old card ran by itself after a restart")
                self.assertEqual(r["apply_buttons"], 2)
                self.assertIn("Not applied", r["status"])
                self.assertEqual(len(r["clicked"]), 1)
                self.assertIs(r["clicked"][0].get("approved_by_user"), True)

    def test_fresh_answer_auto_runs_without_claiming_approval(self):
        for name, b in self.browsers:
            with self.subTest(browser=name):
                r = self._run(b, "never_ask", 1)
                self.assertEqual(r["errors"], [])
                self.assertEqual([p.get("action") for p in r["auto"]], ["set_track_volume", "set_track_pan"])
                self.assertTrue(all(p.get("approved_by_user") is not True for p in r["auto"]))

    def test_refused_automatic_action_offers_apply(self):
        for name, b in self.browsers:
            with self.subTest(browser=name):
                r = self._run(b, "ask_destructive", 1, refuse=True)
                self.assertEqual(r["errors"], [])
                self.assertEqual(r["apply_buttons"], 2, "a refused card must offer Apply")
                self.assertIs(r["clicked"][0].get("approved_by_user"), True)

    def test_titles_and_statuses_show_text_not_html_entities(self):
        for name, b in self.browsers:
            with self.subTest(browser=name):
                r = self._run(b, "never_ask", None)
                self.assertEqual(r["titles"][0], "Bass down 12 dB")
                self.assertIn("Bass", r["titles"][1])
                self.assertNotIn("&middot;", r["body"])
                self.assertNotIn("&rarr;", r["body"])
                self.assertNotIn("&amp;", r["body"])
                # plain names and Live's own pan wording; no blank lines stacked around the cards
                self.assertNotIn("TRACK_", r["body"].upper())
                self.assertIn("10R", r["body"])
                self.assertNotRegex(r["bubble"], r'<br>\s*<div class="live-card')
                self.assertNotRegex(r["bubble"], r'live-card-btns">.*?</div>\s*</div>\s*<br>')


if __name__ == "__main__":
    unittest.main()
