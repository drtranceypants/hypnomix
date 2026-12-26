"""Real-browser check that the Assistant draws the app's own cards with no AI connected (daw/js/assistant.js renderBody).

On the real app server (isolated home), in Playwright's Chromium, with no model set up: a card of the app (kind 'card') in
the Assistant's items is drawn between the local messages, at the place where it came, and stays there when messages come
after it; a card that is `gone`, and what was said to an AI, are not drawn. The same for a question that waits for a yes: the
Listener needs no AI for the chat, so its question must be there to read, with every way to answer it, and so must its end."""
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


def choices(card_id, question, **extra):
    """An item as the app's chat gives a card of its own (js/chat_cards.js draws it)."""
    item = {"id": card_id, "rev": 1, "kind": "card", "card": "choices", "v": 1, "title": question, "state": "open",
            "data": {"question": question, "options": [{"id": "o1", "label": "First take", "why": "warm"}], "other": False},
            "actions": []}
    item.update(extra)
    return item


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class TestAssistantCardsWithoutAI(unittest.TestCase):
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

    ROWS = """() => [...document.querySelector('.as-body').children]
        .filter((e) => !e.classList.contains('as-jump-latest'))
        .map((e) => (e.className + ' | ' + e.innerText.replace(/\\s+/g, ' ')).slice(0, 160))"""

    def test_cards_are_drawn_between_the_local_messages_where_they_came(self) -> None:
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_selector("#noEngine button", timeout=15000)
            page.locator("#noEngine button", has_text="demo song").click()
            page.wait_for_function("() => !!(window.HX && window.HX.api && window.HX.api.inApp && window.HX.setAssistantTab && window.HX.chatCards && window.HX.assistantAsk)",
                                   timeout=20000)
            if page.locator("#su-banner .su-b-x").count():
                page.locator("#su-banner .su-b-x").click()
            # the page's first look at the server's (empty) conversation is over, and no later one takes the card below away
            page.wait_for_function("() => !!window.HX.realAssistant.run", timeout=30000)
            page.route("**/api/chat/state*", lambda route: route.abort())
            page.wait_for_timeout(400)
            self.assertFalse(page.evaluate("() => !!window.HX.realAssistant.on"), "this test is about the page with no AI connected")

            before = page.evaluate("() => (window.HX.setAssistantTab('chat'), [...document.querySelector('.as-body').children].length)")
            self.assertGreaterEqual(before, 1)

            # a card of the app arrives: it is drawn, after the messages there are now
            page.evaluate("(c) => { window.HX.realAssistant.items = [c]; window.HX.setAssistantTab('history'); window.HX.setAssistantTab('chat'); }",
                          choices("card-1", "Which take should lead?"))
            page.locator(".as-body", has_text="Which take should lead?").wait_for(timeout=10000)
            rows = page.evaluate(self.ROWS)
            idx = [i for i, r in enumerate(rows) if "Which take should lead?" in r]
            self.assertEqual(len(idx), 1, rows)
            self.assertEqual(idx[0], before, f"the card comes after the {before} messages that were there: {rows}")

            # a message that comes later is below the card, and the card stays where it came
            page.evaluate("() => window.HX.assistantAsk('what is a bus')")
            page.wait_for_function("() => document.querySelector('.as-body').innerText.includes('what is a bus')", timeout=10000)
            rows = page.evaluate(self.ROWS)
            card_at = [i for i, r in enumerate(rows) if "Which take should lead?" in r]
            asked_at = [i for i, r in enumerate(rows) if "what is a bus" in r]
            self.assertEqual(card_at, [before], rows)
            self.assertTrue(asked_at and asked_at[0] > card_at[0], rows)

            # a second card comes after the messages there are by then, below the first
            page.evaluate("(c) => { window.HX.realAssistant.items.push(c); window.HX.setAssistantTab('history'); window.HX.setAssistantTab('chat'); }",
                          choices("card-2", "Keep the second chorus?"))
            page.locator(".as-body", has_text="Keep the second chorus?").wait_for(timeout=10000)
            rows = page.evaluate(self.ROWS)
            first = [i for i, r in enumerate(rows) if "Which take should lead?" in r][0]
            second = [i for i, r in enumerate(rows) if "Keep the second chorus?" in r][0]
            self.assertEqual(first, before, rows)
            self.assertGreater(second, asked_at[0], rows)

            # a card that has gone, and what was said to an AI, are not drawn
            page.evaluate("""(items) => { window.HX.realAssistant.items = items; window.HX.setAssistantTab('history'); window.HX.setAssistantTab('chat'); }""",
                          [choices("card-1", "Which take should lead?", gone=True),
                           {"id": "u1", "kind": "user", "text": "THIS IS A USER ITEM", "rev": 1},
                           choices("card-2", "Keep the second chorus?")])
            page.locator(".as-body", has_text="Keep the second chorus?").wait_for(timeout=10000)
            text = page.locator(".as-body").inner_text()
            self.assertNotIn("Which take should lead?", text)
            self.assertNotIn("THIS IS A USER ITEM", text)
            self.assertEqual(errors, [])
        finally:
            ctx.close()

    def test_the_listeners_question_can_be_read_and_answered(self) -> None:
        ask = {"id": "q1", "rev": 1, "kind": "ask", "what": "listen", "title": "Let the Listener hear this?", "here": False, "options": [],
               "summary": "The loudest part of “Song”: 24 seconds, as a reduced mono copy. It goes to Google Gemini.", "text": "/tmp/part.wav: 0.4 min, to Google Gemini"}
        ctx = self.browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        errors: list[str] = []
        answers: list[dict] = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        show = """([items, pending]) => { const R = window.HX.realAssistant; R.items = items; R.pending = pending;
            window.HX.setAssistantTab('history'); window.HX.setAssistantTab('chat'); }"""
        look = """() => { const c = [...document.querySelectorAll('.as-body .card')].pop();
            return c && { text: c.innerText.replace(/\\s+/g, ' '), buttons: [...c.querySelectorAll('button')].map((b) => b.textContent.trim()),
                          open: !!c.querySelector('details[open]'), asking: document.getElementById('app').classList.contains('as-asking') }; }"""
        try:
            page.goto(f"{self.srv.base}/daw/", wait_until="domcontentloaded")
            page.wait_for_selector("#noEngine button", timeout=15000)
            page.locator("#noEngine button", has_text="demo song").click()
            page.wait_for_function("() => !!(window.HX && window.HX.realAssistant && window.HX.realAssistant.run && window.HX.chat && window.HX.chat.askWords)", timeout=30000)
            page.route("**/api/chat/state*", lambda route: route.abort())
            page.route("**/api/chat/answer", lambda route: (answers.append(route.request.post_data_json), route.fulfill(json={"ok": True})))
            page.wait_for_timeout(400)
            self.assertFalse(page.evaluate("() => !!window.HX.realAssistant.on"), "this test is about the page with no AI connected")

            page.evaluate(show, [[ask], {"id": "q1", "what": "listen"}])
            card = page.evaluate(look)
            self.assertIn("Let the Listener hear this?", card["text"])
            self.assertIn("It goes to Google Gemini.", card["text"])
            self.assertEqual([b.replace(" ", " ") for b in card["buttons"]], ["Send it", "Don’t Esc"])
            self.assertTrue(card["asking"], "the chat makes room for a question that waits")
            self.assertFalse(card["open"], "the long text is there to open, not in the way")

            # Esc says no to the question that can be seen
            self.assertTrue(page.evaluate("() => window.HX.cardKey('Escape')"))
            page.wait_for_function("() => !window.HX.realAssistant.pending")
            self.assertEqual([(a["id"], a["ok"]) for a in answers], [("q1", False)])
            page.evaluate(show, [[dict(ask, answer="declined"), {"id": "n1", "rev": 2, "kind": "note", "text": "Not sent: you declined."}], None])
            body = page.locator(".as-body").inner_text()
            self.assertIn("Not sent", page.evaluate(look)["text"])
            self.assertIn("Not sent: you declined.", body)

            # a long song: all of it or its first minutes, and the answer names which
            answers.clear()
            page.evaluate(show, [[dict(ask, id="q2", options=[{"value": "whole", "label": "Send the whole song (20 min)"}, {"value": "first", "label": "Send the first 12 minutes"}])],
                                 {"id": "q2", "what": "listen"}])
            self.assertEqual(page.evaluate(look)["buttons"][:2], ["Send the whole song (20 min)", "Send the first 12 minutes"])
            page.wait_for_timeout(900)                                   # a click in the first moments of a card is not taken for a yes
            page.get_by_role("button", name="Send the first 12 minutes").click()
            page.wait_for_function("() => !window.HX.realAssistant.pending")
            self.assertEqual([(a["id"], a["ok"], a.get("choice")) for a in answers], [("q2", True, "first")])

            # a model on this computer: nothing is "sent"
            page.evaluate(show, [[dict(ask, id="q3", here=True)], {"id": "q3", "what": "listen"}])
            card = page.evaluate(look)
            self.assertIn("stays on this computer", card["text"])
            self.assertEqual(card["buttons"][0], "Let it listen")
            self.assertEqual(errors, [])
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
