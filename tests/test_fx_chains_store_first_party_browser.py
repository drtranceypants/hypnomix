"""Real-Chrome checks for the FX Chains popover (device rack) and the Store's "Made by HypnoMix" section.
The static server serves the page without the app, so the app's JSON routes are answered by Playwright."""
from __future__ import annotations

import functools
import http.server
import json
import socketserver
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
SHOTS = ROOT.parent / "ai-producer" / "handoffs" / "orchestrator" / "w3-shots"


def _dev(n, uid):
    return {"name": n, "unique_id": uid, "format": "lv2", "bypassed": False, "params": {"Ratio": 3.0}}


CHAINS = [
    {"id": "factory-warm-vocal", "name": "Warm Vocal Chain", "category": "vocal", "tags": ["vocal"], "builtin": True,
     "description": "Clears low rumble, adds a little body and air, and evens out the level.",
     "devices": [_dev("ACE EQ", "urn:ardour:a-eq"), _dev("ACE Compressor (stereo)", "urn:ardour:a-comp#stereo"), _dev("ACE Reverb", "urn:ardour:a-reverb")]},
    {"id": "factory-tight-sub-bass", "name": "Tight Sub Bass", "category": "bass", "tags": ["bass"], "builtin": True,
     "description": "Keeps a bass steady and clean.", "devices": [_dev("ACE EQ", "urn:ardour:a-eq")]},
    {"id": "user-my-guitar", "name": "My Guitar", "category": "guitar", "tags": [], "builtin": False,
     "description": "", "devices": [_dev("ACE Delay", "urn:ardour:a-delay")]},
]
FP = [{"id": "hypnoboard", "name": "HypnoBoard", "kind": "effect", "vendor": "HypnoMix", "plugin_type": "Distortion & Saturation",
       "formats": ["CLAP", "VST3", "AU"], "tags": ["pedalboard", "guitar", "first-party"],
       "about": "A two-row pedalboard for guitar, bass and voice: 68 blocks including amps and cabinets."},
      {"id": "hypnoverb", "name": "HypnoVerb", "kind": "effect", "vendor": "HypnoMix", "plugin_type": "Reverb & Space",
       "formats": ["CLAP", "VST3", "AU"], "tags": ["reverb"], "about": "A lush reverb for voices and pads."}]
STORE = {"version": "x", "items": [{"id": "surge", "name": "Surge XT", "kind": "synth", "formats": ["VST3"], "about": "A synth.", "plugin_type": "Synth", "tags": []}],
         "status": {}, "plugin_types": ["Synth"], "first_party": FP}


def _available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


@unittest.skipUnless(_available(), "Playwright not installed")
class FxChainsAndFirstPartyBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class _Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass
        cls.httpd = socketserver.TCPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(DAW_DIR)))
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        SHOTS.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _page(self, p, vw, vh, theme):
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": vw, "height": vh})
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.on("console", lambda m: errs.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
        state = {"chains": [dict(c) for c in CHAINS]}
        sent = {"save": None, "delete": []}

        def chains(route):
            req = route.request
            if req.method == "GET":
                return route.fulfill(json={"chains": state["chains"], "categories": []})
            if req.method == "POST":
                body = json.loads(req.post_data or "{}")
                sent["save"] = body
                c = dict(body, id="user-new", builtin=False)
                state["chains"].append(c)
                return route.fulfill(json={"ok": True, "chain": c})
            if req.method == "DELETE":
                cid = req.url.rsplit("/", 1)[1]
                sent["delete"].append(cid)
                state["chains"] = [c for c in state["chains"] if c["id"] != cid]
                return route.fulfill(json={"ok": True})
            route.continue_()
        page.route("**/api/daw/fx-chains**", chains)
        page.route("**/api/store/state", lambda r: r.fulfill(json=STORE))
        page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', 'done'); } catch (e) {}")
        page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
        page.wait_for_function("() => window.HX && HX.emulator && document.getElementById('btnFxChains')", timeout=15000)
        page.evaluate("(th) => { HX.emulator.set('default', { silent: true }); if (HX.layoutMode) HX.layoutMode.set('advanced'); document.documentElement.setAttribute('data-theme', th); }", theme)
        page.evaluate("() => document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove())")
        return browser, page, errs, sent

    def test_fx_chains_popover(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            for vw, vh, theme in ((1440, 900, "dark"), (1280, 800, "light")):
                browser, page, errs, sent = self._page(p, vw, vh, theme)
                try:
                    page.click("#btnFxChains")
                    page.wait_for_selector(".fxc-card", timeout=5000)
                    self.assertEqual(page.locator(".fxc-card").count(), 3)
                    self.assertEqual(page.locator(".fxc-card .fxc-lock").count(), 2)
                    self.assertEqual(page.locator(".fxc-card").first.locator(".fxc-devs li").count(), 3)
                    # fits the window, nothing clipped
                    box = page.evaluate("() => { const r = document.querySelector('.fxc-pop').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom, innerWidth, innerHeight]; }")
                    self.assertGreaterEqual(box[0], 0); self.assertGreaterEqual(box[1], 0)
                    self.assertLessEqual(box[2], box[4]); self.assertLessEqual(box[3], box[5])
                    over = page.evaluate("() => Array.from(document.querySelectorAll('.fxc-pop button, .fxc-pop input, .fxc-pop select')).filter(e => e.getClientRects().length && e.scrollWidth > e.clientWidth + 2 && e.tagName === 'BUTTON').map(e => e.textContent)")
                    self.assertEqual(over, [])
                    # filters
                    page.click(".fxc-seg button[data-k=mine]")
                    self.assertEqual(page.locator(".fxc-card").count(), 1)
                    page.click(".fxc-seg button[data-k=builtin]")
                    self.assertEqual(page.locator(".fxc-card").count(), 2)
                    page.fill(".fxc-pop input[type=search]", "bass")
                    self.assertEqual(page.locator(".fxc-card").count(), 1)
                    page.fill(".fxc-pop input[type=search]", "")
                    page.click(".fxc-seg button[data-k=all]")
                    page.screenshot(path=str(SHOTS / f"fx-chains-browser-{theme}.png"))
                    # save this track's chain: no inserts in the mock track -> a plain message, no request
                    page.click("[data-act=save]")
                    page.fill(".fxc-form input", "Test chain")
                    page.click(".fxc-form .btn.primary")
                    page.wait_for_selector(".fxc-note:not(:empty)", timeout=3000)
                    self.assertIsNone(sent["save"])
                    page.click(".fxc-form .btn:not(.primary)")
                    # delete asks once
                    page.click(".fxc-seg button[data-k=mine]")
                    page.click("[data-act=delete]")
                    page.wait_for_selector(".hx-confirm", timeout=3000)
                    page.locator(".hx-confirm button:has-text('Delete')").click()
                    page.wait_for_function("() => document.querySelectorAll('.fxc-card').length === 0", timeout=3000)
                    self.assertEqual(sent["delete"], ["user-my-guitar"])
                    # Escape closes
                    page.keyboard.press("Escape")
                    self.assertEqual(page.locator(".fxc-pop").count(), 0)
                    self.assertEqual(errs, [])
                finally:
                    browser.close()

    def test_store_made_by_hypnomix(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            for vw, vh, theme in ((1440, 900, "dark"), (1280, 800, "light")):
                browser, page, errs, _ = self._page(p, vw, vh, theme)
                try:
                    page.evaluate("() => HX.openAppOverlay('store')")
                    page.wait_for_selector(".hx-fp-card", timeout=5000)
                    self.assertEqual(page.locator(".hx-fp-card").count(), 2)
                    self.assertIn("Made by HypnoMix", page.locator(".hx-fp-title").inner_text())
                    self.assertEqual(page.locator(".hx-fp-card button:has-text('Open in Setup')").count(), 2)
                    # no download/install button on first-party cards
                    self.assertEqual(page.locator(".hx-fp-card button:has-text('Install')").count(), 0)
                    # the section sits above the type pills and the grid
                    y = page.evaluate("() => [document.querySelector('.hx-fp').getBoundingClientRect().top, document.querySelector('.hx-ov-pills').getBoundingClientRect().top]")
                    self.assertLess(y[0], y[1])
                    # search includes them
                    page.fill("input.hx-ov-search", "reverb")
                    visible = page.evaluate("() => Array.from(document.querySelectorAll('.hx-fp-card')).filter(c => !c.hidden).map(c => c.dataset.id)")
                    self.assertEqual(visible, ["hypnoverb"])
                    page.fill("input.hx-ov-search", "")
                    page.screenshot(path=str(SHOTS / f"store-first-party-browser-{theme}.png"))
                    self.assertEqual(errs, [])
                finally:
                    browser.close()


if __name__ == "__main__":
    unittest.main()
