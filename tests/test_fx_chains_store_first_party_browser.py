"""Real-Chrome checks for the FX Chains popover (device rack) and the Store's "Made by HypnoMix" section.
The static server serves the page without the app, so the app's JSON routes are answered by Playwright."""
from __future__ import annotations

import functools
import http.server
import json
import threading
import unittest
from pathlib import Path
from tests._browserjob import needs_browser, skip_or_fail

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
      {"id": "hypnobalance", "name": "HypnoBalance", "kind": "effect", "vendor": "HypnoMix", "plugin_type": "Analyzer & Utility",
       "formats": ["CLAP", "VST3", "AU"], "tags": ["loudness"],
       "about": "Keeps a mix level with a LUFS loudness meter (ITU-R BS.1770) and a gentle balance. More text follows."},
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


@needs_browser(_available(), "Playwright is not installed")
class FxChainsAndFirstPartyBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class _Quiet(http.server.SimpleHTTPRequestHandler):
            protocol_version = "HTTP/1.1"   # keep connections open: the page loads dozens of files

            def log_message(self, *a):
                pass
        # threaded: Chromium opens spare connections, and with a one-at-a-time server some of the page's scripts
        # did not load on GitHub's Windows runner (HX.layoutMode, HX.setView or HX.emulator never appeared)
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(DAW_DIR)))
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
        page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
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

    FAKE = """() => {
      const plugs = { }; window.__calls = [];
      const t = HX.track(HX.S.ui.trackId); t.real = true;
      plugs[t.id] = [{ index: 0, name: 'Existing EQ', enabled: true }];
      t.devices = [{ real: true, name: 'Existing EQ', uid: 'Existing EQ', on: true, params: [], loaded: true, index: 0 }];
      HX.mcp.connected = true; HX.mcp.has = () => true;
      HX.liveEngine = HX.liveEngine || {}; HX.liveEngine.refresh = async () => {};
      HX.mcp.call = async (tool, args) => {
        window.__calls.push([tool, args.pluginIndex === undefined ? args.uniqueId : args.pluginIndex]);
        const L = plugs[args.id] = plugs[args.id] || [];
        if (tool === 'track_get_info') return { plugins: L.map((p) => Object.assign({}, p)) };
        if (tool === 'plugin_add_by_unique_id') { const i = L.length ? Math.max(...L.map((p) => p.index)) + 1 : 0; L.push({ index: i, name: args.uniqueId, enabled: args.enabled !== false }); return {}; }   // no pluginIndex on purpose
        if (tool === 'plugin_remove') { const k = L.findIndex((p) => p.index === args.pluginIndex); if (k >= 0) L.splice(k, 1); L.forEach((p, n) => { p.index = n; }); return {}; }
        if (tool === 'plugin_set_enabled') { const p = L.find((x) => x.index === args.pluginIndex); if (p) p.enabled = args.enabled; return {}; }
        if (tool === 'plugin_get_description') return { parameters: [{ label: 'Ratio', index: 3, isInput: true }] };
        return {};
      };
      window.__plugs = () => plugs[t.id].map((p) => p.name + (p.enabled ? '' : ' (off)'));
    }"""

    def test_load_is_one_undo_step_append_replace_and_bypass(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser, page, errs, _ = self._page(p, 1440, 900, "dark")
            try:
                page.evaluate(self.FAKE)
                page.click("#btnFxChains")
                page.wait_for_selector(".fxc-card")
                # Append: the 3 devices land after the existing one even though the engine gave no pluginIndex
                page.locator(".fxc-card[data-id=factory-warm-vocal] [data-act=load]").click()
                page.wait_for_function("() => window.__plugs().length === 4", timeout=5000)
                self.assertEqual(page.evaluate("() => window.__plugs()"), ["Existing EQ", "urn:ardour:a-eq", "urn:ardour:a-comp#stereo", "urn:ardour:a-reverb"])
                self.assertEqual(page.evaluate("() => HX.S.history[HX.S.history.length - 1].label"), "Load chain \u201cWarm Vocal Chain\u201d")
                page.screenshot(path=str(SHOTS / "fx-chains-loaded-dark.png"))
                # A/B bypass: the added inserts go off and on, the old one is untouched
                page.click("[data-act=bypass]")
                page.wait_for_function("() => window.__plugs().filter(n => n.includes('(off)')).length === 3", timeout=3000)
                self.assertEqual(page.evaluate("() => window.__plugs()[0]"), "Existing EQ")
                page.click("[data-act=bypass]")
                page.wait_for_function("() => !window.__plugs().some(n => n.includes('(off)'))", timeout=3000)
                # one undo removes exactly the three added inserts
                page.evaluate("() => HX.undo()")
                page.wait_for_function("() => window.__plugs().length === 1", timeout=5000)
                self.assertEqual(page.evaluate("() => window.__plugs()"), ["Existing EQ"])
                self.assertEqual(page.locator("[data-act=bypass]").count(), 0)
                # Replace: the old insert goes first; undo puts it back and removes the new ones
                page.click(".fxc-seg button[data-k=replace]")
                page.locator(".fxc-card[data-id=factory-tight-sub-bass] [data-act=load]").click()
                page.wait_for_function("() => window.__plugs().length === 1 && window.__plugs()[0] === 'urn:ardour:a-eq'", timeout=5000)
                page.evaluate("() => HX.undo()")
                page.wait_for_function("() => window.__plugs().length === 1 && window.__plugs()[0] === 'Existing EQ'", timeout=5000)
                self.assertEqual(page.evaluate("() => window.__calls.filter(c => c[0] === 'plugin_remove').length"), 5)
                self.assertEqual(errs, [])
            finally:
                browser.close()

    def test_a_store_install_is_followed_to_its_end(self):
        """The Store window said "Queued" for ever: no failure, no question, no end was ever shown there."""
        from playwright.sync_api import sync_playwright
        item = dict(STORE["items"][0], method="bundles", verification="none", size="146 MB", homepage="https://example.org/",
                    source={"type": "github", "repo": "maker/synth"}, note="The maker calls it a preview.")
        kept = dict(item, id="drone", name="Drone", method="pkg", verification="pinned")
        jobs, asked, state = {}, [], {"installed": {}}

        def install(route):
            body = json.loads(route.request.post_data or "{}")
            asked.append(body)
            iid = body["id"]
            jobs[iid] = {"action": "install", "phase": "download", "got": 73_000_000, "total": 146_000_000, "ended": None}
            route.fulfill(json=jobs[iid])

        def end(iid, **how):
            jobs[iid] = dict(jobs[iid], ended=1.0, **how)

        with sync_playwright() as p:
            browser, page, errs, _ = self._page(p, 1280, 800, "dark")
            try:
                page.route("**/api/store/state", lambda r: r.fulfill(json=dict(STORE, items=[item, kept])))
                page.route("**/api/store/jobs", lambda r: r.fulfill(json={"jobs": jobs, "status": state["installed"]}))
                page.route("**/api/store/install", install)
                page.route("**/api/store/forget", lambda r: r.fulfill(json={"ok": True}))
                page.evaluate("() => HX.openAppOverlay('store')")
                card = page.locator("[data-store-id=surge]")
                card.wait_for(timeout=5000)
                # what to know first, and where it comes from
                card.locator("summary").click()
                for words in ("The maker calls it a preview.", "cannot be checked", "github.com/maker/synth/releases"):
                    self.assertIn(words, card.inner_text())
                button, job = card.locator(".hx-ov-card-acts button"), card.locator(".hx-store-job")
                button.click()
                page.wait_for_function("() => /Downloading 73 MB of 146 MB/.test(document.querySelector('[data-store-id=surge]').innerText)", timeout=5000)
                self.assertTrue(button.is_disabled())
                self.assertNotIn("Queued", card.inner_text())
                # no network: said on the card, and it can be tried again
                end("surge", error="could not reach GitHub. Check your internet connection and try again (Connection refused)")
                card.locator(".hx-store-job.err").wait_for(timeout=5000)
                self.assertIn("Check your internet connection", job.inner_text())
                self.assertIn("Nothing was installed.", job.inner_text())
                self.assertEqual(button.inner_text(), "Install Free")
                card.locator("button:has-text('Try again')").click()
                # nothing to check the download against: asked first, installed only after the yes
                end("surge", error="not verified", unverified="not verified")
                card.locator(".hx-store-job.ask").wait_for(timeout=5000)
                self.assertEqual([a["unverified"] for a in asked], [False, False])
                card.locator("button:has-text('Install anyway')").click()
                page.wait_for_function("() => /Downloading/.test(document.querySelector('[data-store-id=surge]').innerText)", timeout=5000)
                self.assertTrue(asked[-1]["unverified"])
                state["installed"] = {"surge": {"installed": True, "method": "bundles"}}
                end("surge", result={"entry": {"method": "bundles", "paths": ["/x"]}})
                card.locator(".hx-store-job.ok").wait_for(timeout=5000)
                self.assertIn("Installed", button.inner_text())
                # an installer that was only kept is not called installed
                drone = page.locator("[data-store-id=drone]")
                drone.locator(".hx-ov-card-acts button").click()
                state["installed"]["drone"] = {"installed": True, "method": "pkg"}
                end("drone", result={"entry": {"method": "pkg", "note": "Read it, then run it yourself."}})
                drone.locator(".hx-store-job.pkg").wait_for(timeout=5000)
                self.assertEqual(drone.locator(".hx-ov-card-acts button").inner_text(), "Show installer")
                self.assertEqual(errs, [])
            finally:
                browser.close()

    def test_waits_for_the_plugin_scan_and_can_be_cancelled(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser, page, errs, _ = self._page(p, 1440, 900, "dark")
            try:
                page.evaluate(self.FAKE)
                page.evaluate("""() => { const real = HX.mcp.call; window.__scanLeft = 2;
                  HX.mcp.call = async (tool, args) => { if (tool === 'plugin_add_by_unique_id' && window.__scanLeft > 0) { window.__scanLeft--; throw new Error('Plug-in scan in progress'); } return real(tool, args); }; }""")
                page.click("#btnFxChains")
                page.wait_for_selector(".fxc-card")
                page.locator(".fxc-card[data-id=factory-warm-vocal] [data-act=load]").click()
                page.wait_for_selector(".fxc-scan:not([hidden])", timeout=4000)
                self.assertIn("still being scanned", page.locator(".fxc-scan").inner_text())
                page.screenshot(path=str(SHOTS / "fx-chains-scanning-dark.png"))
                page.wait_for_function("() => window.__plugs().length === 4", timeout=15000)
                self.assertEqual(page.locator(".fxc-scan:not([hidden])").count(), 0)
                self.assertNotIn("not found", page.evaluate("() => Array.from(document.querySelectorAll('.toast')).map(t => t.textContent).join(' ')"))
                # cancel: nothing added, and no "missing" report
                page.evaluate("() => { HX.undo(); }")
                page.wait_for_function("() => window.__plugs().length === 1", timeout=5000)
                page.evaluate("() => { window.__scanLeft = 1000; }")
                page.locator(".fxc-card[data-id=factory-tight-sub-bass] [data-act=load]").click()
                page.wait_for_selector("[data-act=cancel-scan]", timeout=4000)
                page.click("[data-act=cancel-scan]")
                page.wait_for_function("() => !document.querySelector('.fxc-scan:not([hidden])')", timeout=6000)
                self.assertEqual(page.evaluate("() => window.__plugs().length"), 1)
                self.assertEqual(errs, [])
            finally:
                browser.close()

    def test_library_button_name_popover_clearance_and_no_track(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            for vw, vh, theme in ((1440, 900, "dark"), (1280, 800, "light")):
                browser, page, errs, _ = self._page(p, vw, vh, theme)
                try:
                    self.assertEqual(page.locator("#btnFxChains").inner_text().strip(), "Chain Library")
                    self.assertGreaterEqual(page.locator("#btnFxChains .fxc-ico svg").count(), 1)
                    page.click("#btnFxChains")
                    page.wait_for_selector(".fxc-card")
                    top = page.evaluate("() => document.querySelector('.fxc-pop').getBoundingClientRect().top")
                    bar = page.evaluate("() => Math.max(...Array.from(document.querySelectorAll('.appbar, .topbar, #transport')).filter(e => e.getClientRects().length).map(e => e.getBoundingClientRect().bottom))")
                    self.assertGreaterEqual(top, bar - 1, "the popover must stay below the menus and view tabs")
                    # Cancel returns focus to the Save button
                    page.click("[data-act=save]")
                    page.click(".fxc-form .btn:not(.primary)")
                    self.assertEqual(page.evaluate("() => document.activeElement && document.activeElement.dataset.act"), "save")
                    # no track selected: disabled with a hint, no crash
                    page.evaluate("() => { HX.S.ui.trackId = null; }")
                    page.keyboard.press("Escape"); page.click("#btnFxChains")
                    page.wait_for_selector(".fxc-card")
                    self.assertTrue(page.locator("[data-act=save]").is_disabled())
                    self.assertIn("Select a track", page.locator("#fxcHint").inner_text())
                    self.assertNotIn("null", page.locator(".fxc-foot").inner_text())
                    # edit a user chain in place, per-chain export
                    page.evaluate("() => { HX.S.ui.trackId = HX.S.session.tracks[0].id; }")
                    page.fill(".fxc-pop input[type=search]", "guitar")
                    page.click("[data-act=edit]")
                    page.fill(".fxc-form input[aria-label='Chain name']", "My Guitar 2")
                    page.click(".fxc-form .btn.primary")
                    page.wait_for_function("() => !document.querySelector('.fxc-form')", timeout=3000)
                    self.assertGreaterEqual(page.locator("[data-act=export]").count(), 1)
                    self.assertEqual(errs, [])
                finally:
                    browser.close()

    def test_a_confirm_sits_above_the_chain_library_on_a_small_screen(self):
        """A confirm (e.g. Delete a chain) is a modal alert: on a small screen it must not end up under the Chain Library,
        where its buttons cannot be clicked (seen at 1024x700 and 1280x720 before 1.7.0 shipped)."""
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            for vw, vh, theme in ((1024, 700, "dark"), (1280, 720, "light")):
                browser, page, errs, _ = self._page(p, vw, vh, theme)
                try:
                    page.click("#btnFxChains")
                    page.wait_for_selector(".fxc-card")
                    page.evaluate("() => { window.__ans = 'pending'; HX.confirm('Delete this chain?', 'A test.', 'Delete').then(v => { window.__ans = v; }); }")
                    page.wait_for_selector(".hx-confirm button", timeout=3000)
                    page.wait_for_timeout(200)                        # the confirm's fade-in
                    covered = page.evaluate("""() => Array.from(document.querySelectorAll('.hx-confirm button')).filter(b => {
                        const r = b.getBoundingClientRect(); const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                        return !(e && (e === b || b.contains(e))); }).map(b => b.textContent.trim())""")
                    self.assertEqual(covered, [], f"{vw}x{vh}: confirm buttons covered by another element")
                    z = page.evaluate("() => [document.querySelector('.hx-confirm'), document.querySelector('.fxc-pop')].map(e => +getComputedStyle(e).zIndex || 0)")
                    self.assertGreater(z[0], z[1], "the confirm must stack above the Chain Library wherever the two meet")
                    page.click(".hx-confirm button:has-text('Delete')", timeout=3000)
                    page.wait_for_function("() => window.__ans !== 'pending'", timeout=3000)
                    self.assertTrue(page.evaluate("window.__ans"))
                    self.assertEqual(errs, [])
                finally:
                    browser.close()

    def test_a_search_puts_the_plugin_of_that_name_first(self):
        """"nam" is in "dynamics" too: the recommended compressors stood before Neural Amp Modeler (NAM)."""
        from playwright.sync_api import sync_playwright
        items = [{"id": "squash", "name": "Squash", "kind": "effect", "formats": ["VST3"], "about": "Tames dynamics.",
                  "plugin_type": "Compressor & Dynamics", "tags": [], "pick": True, "order": 90},
                 {"id": "nam", "name": "Neural Amp Modeler (NAM)", "kind": "effect", "formats": ["VST3"], "about": "Plays amps.",
                  "plugin_type": "Distortion & Saturation", "tags": [], "order": 29}]
        with sync_playwright() as p:
            browser, page, errs, _ = self._page(p, 1280, 800, "dark")
            try:
                page.route("**/api/store/state", lambda r: r.fulfill(json=dict(STORE, items=items)))
                page.evaluate("() => HX.openAppOverlay('store')")
                page.wait_for_selector("[data-store-id=nam]", timeout=5000)
                order = "() => Array.from(document.querySelectorAll('[data-store-id]')).map(c => c.dataset.storeId)"
                self.assertEqual(page.evaluate(order), ["squash", "nam"])
                page.fill("input.hx-ov-search", "NAM")
                self.assertEqual(page.evaluate(order), ["nam", "squash"])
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
                    self.assertEqual(page.locator(".hx-fp-card").count(), 3)
                    self.assertIn("Made by HypnoMix", page.locator(".hx-fp-title").inner_text())
                    self.assertEqual(page.locator(".hx-fp-card button:has-text('Open in Setup')").count(), 3)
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
                    # the pitch stops at a real sentence end, not inside "BS.1770"
                    pitch = page.locator(".hx-fp-card[data-id=hypnobalance] .hx-fp-pitch").inner_text()
                    self.assertIn("BS.1770)", pitch)
                    self.assertNotIn("More text", pitch)
                    # the type filter applies to the section
                    page.select_option("select[aria-label='Filter by plugin type']", "Synth")
                    self.assertEqual(page.evaluate("() => Array.from(document.querySelectorAll('.hx-fp-card')).filter(c => !c.hidden).length"), 0)
                    page.select_option("select[aria-label='Filter by plugin type']", "all")
                    # searching for a first-party plug-in shows no "No matching" card beside its match
                    page.fill("input.hx-ov-search", "hypnoboard")
                    self.assertNotIn("No matching", page.locator(".hx-ov-grid").inner_text())
                    page.fill("input.hx-ov-search", "")
                    # the counts on the type buttons follow the search, as in the Store tab
                    types = "() => [...document.querySelectorAll('.hx-store-pill'), document.querySelector('.hx-store-sel').options[0]].map(b => b.textContent)"
                    self.assertEqual(page.evaluate(types), ["All Types (1)", "Synth (1)", "All Types (1)"])
                    page.fill("input.hx-ov-search", "reverb")
                    self.assertEqual(page.evaluate(types), ["All Types (0)", "All Types (0)"])
                    page.fill("input.hx-ov-search", "")
                    self.assertEqual(page.evaluate(types), ["All Types (1)", "Synth (1)", "All Types (1)"])
                    # the button opens the guided setup at its Extras step
                    page.evaluate("() => { window.__setupAt = null; window.openSetup = (a) => { window.__setupAt = a; }; }")
                    page.locator(".hx-fp-card button:has-text('Open in Setup')").first.click()
                    self.assertEqual(page.evaluate("() => window.__setupAt"), "extras")
                    page.evaluate("() => HX.openAppOverlay('store')")
                    page.wait_for_selector(".hx-fp-card", timeout=5000)
                    page.screenshot(path=str(SHOTS / f"store-first-party-browser-{theme}.png"))
                    self.assertEqual(errs, [])
                finally:
                    browser.close()


if __name__ == "__main__":
    unittest.main()
