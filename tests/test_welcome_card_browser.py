"""Real-browser check: the DAW's "Welcome to HypnoMix" setup card must not cover the Assistant (1221 ratchet).

In the Simple layout the Assistant docks along the bottom, and the card's corner (bottom right) sat over its header
buttons (Talk to AI, voice, Menu, minimise) and the end of its input. On the real app server (isolated home, setup not
done, so the card shows), in Playwright's Chromium, at 1440x900 and 1280x800 and after a resize: no visible Assistant
control overlaps the card, the card stays on screen, and in the Advanced layout (Assistant elsewhere) the card keeps
its corner.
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




OVERLAP = """() => {
  const b = document.getElementById('su-banner');
  if (!b || b.hidden) return { banner: null };
  const br = b.getBoundingClientRect();
  const as = document.getElementById('assistant');
  const hits = [];
  if (as) {
    for (const el of as.querySelectorAll('textarea, input, button, select, [contenteditable="true"]')) {
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none') continue;
      // only the part you can see: a control scrolled out of the Assistant's own scroll area is not covered by the card
      const r0 = el.getBoundingClientRect();
      let l = r0.left, t = r0.top, rr = r0.right, bb = r0.bottom;
      for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
        const ov = getComputedStyle(a);
        if (/(auto|scroll|hidden|clip)/.test(ov.overflow + ov.overflowX + ov.overflowY)) {
          const c = a.getBoundingClientRect();
          l = Math.max(l, c.left); t = Math.max(t, c.top); rr = Math.min(rr, c.right); bb = Math.min(bb, c.bottom);
        }
        if (a === as) break;
      }
      if (rr - l < 2 || bb - t < 2) continue;
      const ix = Math.min(rr, br.right) - Math.max(l, br.left);
      const iy = Math.min(bb, br.bottom) - Math.max(t, br.top);
      if (ix > 1 && iy > 1) hits.push((el.id ? '#' + el.id : el.tagName.toLowerCase()) + ' ' + (el.getAttribute('aria-label') || el.textContent || el.placeholder || '').trim().slice(0, 24));
    }
  }
  return { banner: [br.left, br.top, br.right, br.bottom], vw: innerWidth, vh: innerHeight, hits,
           bottom: getComputedStyle(b).bottom };
}"""


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class WelcomeCardLeavesTheAssistantFree(unittest.TestCase):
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

    def _open(self, vw, vh, layout=None):
        ctx = self.browser.new_context(viewport={"width": vw, "height": vh})
        page = ctx.new_page()
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")
        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => !!(window.HX && document.getElementById('app'))", timeout=30000)
        # the same wait as test_remix_mode_browser: #noEngine can appear well after load on a slow runner
        page.wait_for_function("""() => {
            const a = document.getElementById('app'), ne = document.getElementById('noEngine');
            const shown = !!(ne && !ne.hidden && getComputedStyle(ne).display !== 'none');
            const demo = !!(ne && Array.from(ne.querySelectorAll('button')).some(b => /demo song/i.test(b.textContent || '')));
            return (a && !a.inert && !shown) || demo;
        }""", timeout=30000)
        demo = page.locator("#noEngine button:visible", has_text="demo song")
        if demo.count():
            demo.first.click()
            page.wait_for_function("() => { const a = document.getElementById('app'); return a && a.dataset.mode === 'demo' && !a.inert; }", timeout=30000)
        if layout:
            page.evaluate("m => { if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set(m); }", layout)
        page.wait_for_function("() => { const b = document.getElementById('su-banner'); return !!(b && !b.hidden); }", timeout=30000)
        page.wait_for_timeout(400)
        return ctx, page

    def _check(self, page, label):
        out = page.evaluate(OVERLAP)
        self.assertIsNotNone(out["banner"], f"[{label}] the Welcome card should show on a first start")
        self.assertEqual(out["hits"], [], f"[{label}] the Welcome card covers Assistant controls: {out['hits']}")
        l, t, r, b = out["banner"]
        self.assertGreaterEqual(t, 0, f"[{label}] card off the top: {out}")
        self.assertGreaterEqual(l, 0, f"[{label}] card off the left: {out}")
        self.assertLessEqual(b, out["vh"], f"[{label}] card off the bottom: {out}")
        self.assertLessEqual(r, out["vw"], f"[{label}] card off the right: {out}")
        return out

    def test_simple_layout_card_sits_clear_of_the_docked_assistant(self):
        for vw, vh in ((1440, 900), (1280, 800)):
            ctx, page = self._open(vw, vh)
            try:
                self._check(page, f"{vw}x{vh}")
                page.set_viewport_size({"width": 1366, "height": 768})
                page.wait_for_timeout(400)
                self._check(page, f"{vw}x{vh} resized to 1366x768")
            finally:
                ctx.close()

    def test_card_and_tour_offer_sit_beside_the_track_headers(self):
        """With a song open their corner is where Mute, Solo and the volume of the lower tracks are."""
        over = """(sel) => {
            const c = document.querySelector(sel).getBoundingClientRect(), b = document.querySelector('.arr-body').getBoundingClientRect();
            const heads = [...document.querySelectorAll('.arr-headers .th')].map((t) => t.getBoundingClientRect()).filter((r) => r.top < b.bottom && r.bottom > b.top);
            return { heads: heads.length, over: heads.filter((r) => c.left < r.right && c.right > r.left && c.top < r.bottom && c.bottom > r.top).length,
                     inside: c.left >= 0 && c.top >= 0 && c.right <= innerWidth && c.bottom <= innerHeight };
        }"""
        for vw, vh in ((1440, 900), (1280, 800)):
            ctx, page = self._open(vw, vh)
            try:
                page.evaluate("() => HX.setView('arrange')")
                page.wait_for_timeout(900)
                for sel in ("#su-banner", ".tour-offer"):
                    if sel == ".tour-offer":
                        page.evaluate("""() => { document.getElementById('su-banner').remove(); HX.setupPending = false;
                            const o = document.createElement('section'); o.className = 'tour-offer';
                            o.innerHTML = '<b>New here?</b><p>' + HX.TOURS.ui.offerText + '</p><div class="row"><button class="btn primary">Show me around</button><button class="btn">Not now</button></div>';
                            document.body.append(o); }""")
                        page.wait_for_timeout(900)
                    out = page.evaluate(over, sel)
                    self.assertGreater(out["heads"], 1, out)
                    self.assertEqual(out["over"], 0, f"[{vw}x{vh}] {sel} covers track headers: {out}")
                    self.assertTrue(out["inside"], f"[{vw}x{vh}] {sel} is not on the screen: {out}")
            finally:
                ctx.close()

    def test_guided_review_has_its_chat_to_itself(self):
        ctx, page = self._open(1280, 800)
        shown = "() => document.getElementById('su-banner').getClientRects().length > 0"
        try:
            self.assertTrue(page.evaluate(shown))
            page.evaluate("() => { HX.guidedReview.setLayout('guided', { localOnly: true }); HX.setView('review'); }")
            page.wait_for_selector("#guidedReviewShell", timeout=10000)
            self.assertFalse(page.evaluate(shown), "the Welcome card covers the guided chat's Send button")
            page.evaluate("() => HX.setView('arrange')")
            self.assertTrue(page.evaluate(shown), "the Welcome card is still there afterwards")
            page.wait_for_timeout(400)
            self._check(page, "back in Arrange")
        finally:
            ctx.close()

    def test_the_start_screen_is_all_there_to_read_and_press(self):
        """On a window of 1024x720 the card lay over New Project and the end of every line, and the line that sets the
        height of the chat (which waits behind the start screen) ran through the buttons."""
        for vw, vh in ((1440, 900), (1280, 800), (1024, 720)):
            with self.subTest(size=(vw, vh)):
                ctx = self.browser.new_context(viewport={"width": vw, "height": vh})
                try:
                    page = ctx.new_page()
                    page.goto(self.srv.base + "/daw/", wait_until="load")
                    page.wait_for_function("() => { const n = document.getElementById('noEngine'), b = document.getElementById('su-banner'); return n && !n.hidden && b && !b.hidden; }", timeout=30000)
                    page.wait_for_timeout(900)
                    out = page.evaluate("""() => {
                      const b = document.getElementById('su-banner').getBoundingClientRect();
                      const over = [...document.querySelectorAll('.noeng-box button, .noeng-box p, .noeng-box h2')].filter((e) => {
                        const q = e.getBoundingClientRect(); return q.width && q.left < b.right && q.right > b.left && q.top < b.bottom && q.bottom > b.top; }).map((e) => e.textContent.trim().slice(0, 40));
                      const line = document.querySelector('.as-resize');
                      return { over, line: line ? getComputedStyle(line).visibility : 'hidden' };
                    }""")
                    self.assertEqual(out, {"over": [], "line": "hidden"})
                finally:
                    ctx.close()

    def test_card_keeps_its_corner_when_the_assistant_is_elsewhere(self):
        ctx, page = self._open(1440, 900, layout="advanced")
        try:
            out = self._check(page, "advanced 1440x900")
            if not out["hits"]:
                as_rect = page.evaluate("() => { const r = document.getElementById('assistant').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }")
                l, t, r, b = out["banner"]
                overlaps = l < as_rect[2] and r > as_rect[0] and t < as_rect[3] and b > as_rect[1]
                if not overlaps:
                    self.assertEqual(out["bottom"], "42px", out)
        finally:
            ctx.close()

    # "What HypnoDAW can do": each button, and what is on the screen once it was pressed
    OPENS = {
        "record": "HX.S.ui.view === 'record'", "loops": "HX.S.ui.view === 'session'", "remix": "HX.S.ui.view === 'remix'",
        "review": "HX.S.ui.view === 'review'", "beat": "seen('.gd-modal')", "part": "seen('#hxAskAiRegenerateBtn')",
        "jam": "seen('#btnCloseHypnoJam')", "feel": "seen('#hxHumanFeelTitle')", "amp": "seen('#hxAmpModeler')",
        "automix": "seen('#hxAmxSearch')", "time": "seen('#hxMixSnaps') && /Time Travel/.test(document.querySelector('.hx-ms-heading').textContent)", "share": "seen('#hxCollabTitle')",
        "store": "seen('#appOverlay')", "teach": "seen('#appOverlay')",
        "stems": "said() || seen('[role=dialog]')", "notes": "said() || seen('[role=dialog]')",
        "sounds": "document.activeElement.tagName === 'INPUT' && !document.querySelector('#assistant').contains(document.activeElement)",
        "assistant": "document.activeElement.tagName === 'INPUT' && document.querySelector('#assistant').contains(document.activeElement)",
    }

    def test_every_button_of_what_it_can_do_opens_its_place(self):
        ctx, page = self._open(1440, 900)
        try:
            page.evaluate("""() => {
                window.seen = q => [...document.querySelectorAll(q)].some(e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden');
                window.said = () => (window.__toasts || []).length > 0;
                const t = HX.toast; HX.toast = function (m) { (window.__toasts = window.__toasts || []).push(String(m)); return t.apply(this, arguments); };
            }""")
            page.click("#btnHelpMenu")
            page.click("#btnHelpCan")
            keys = page.eval_on_selector_all("#su-can [data-go]", "bs => bs.map(b => b.dataset.go)")
            self.assertEqual(sorted(keys), sorted(self.OPENS), "a button without a check, or a check without its button")
            box = page.evaluate("() => { const b = document.querySelector('#su-can .box'); return [b.scrollWidth, b.clientWidth, document.activeElement.id]; }")
            self.assertLessEqual(box[0], box[1] + 1, "the page scrolls sideways")
            self.assertEqual(box[2], "su-can-t", "the page takes the focus")
            page.keyboard.press("Escape")
            self.assertEqual(page.locator("#su-can").count(), 0, "Escape closes it")
            # also over a drawer that is open already: Help is one click away from everywhere
            page.evaluate("() => { HX.studioTools.timeTravel(); window.openWhatItCanDo(); }")
            top = page.evaluate("() => { const r = document.querySelector('#hxMixSnaps').getBoundingClientRect(); return !!document.elementFromPoint(r.left + 40, r.top + 20).closest('#su-can'); }")
            self.assertTrue(top, "an open drawer lies over the page")
            page.keyboard.press("Escape")
            for key in keys:
                with self.subTest(key):
                    page.evaluate("() => { window.__toasts = []; HX.setView('arrange'); if (document.activeElement) document.activeElement.blur(); window.openWhatItCanDo(); }")
                    page.click(f"#su-can [data-go={key}]")
                    page.wait_for_function("() => " + self.OPENS[key], timeout=15000)
                    self.assertEqual(page.locator("#su-can").count(), 0)
                    self.assertIn("/daw/", page.url, "it stays in the song")
                    page.evaluate("() => { if (HX.closeAppOverlay) HX.closeAppOverlay(); }")
                    for _ in range(3):
                        page.keyboard.press("Escape")
        finally:
            ctx.close()

    def test_a_part_can_be_added_from_the_menu_and_compose_opens_when_asked(self):
        ctx, page = self._open(1440, 900)
        try:
            self.assertFalse(page.evaluate("() => HX.getGenerativeMode()"))
            page.evaluate("() => HX.triggerNativeMenu('#btnCreateAiPart')")       # used to do nothing at all with the mode off
            page.click(".cr-part-ov button:has-text('Open Full Compose Studio')")
            page.wait_for_function("() => HX.S.ui.view === 'create' && !document.getElementById('tabCreate').hidden", timeout=10000)
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
