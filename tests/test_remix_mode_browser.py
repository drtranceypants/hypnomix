"""Real-browser Playwright E2E + geometry & hit-test verification for HypnoDAW Remix Mode."""
from __future__ import annotations

import functools
import http.server
import os
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
import tempfile
SHOT_DIR = Path(os.environ.get("REMIX_SHOT_DIR", str(Path(tempfile.gettempdir()) / "hx_remix_mode_verify")))


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return


def _start_static_server(directory: Path):
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _has_playwright() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


@unittest.skipUnless(_has_playwright(), "playwright not installed")
class TestRemixModeBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.url = cls.srv.base + "/daw/"
        SHOT_DIR.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def _geometry_audit(self, page, label: str):
        report = page.evaluate("""() => {
            const clipIssues = [];
            const svgIssues = [];
            const btns = Array.from(document.querySelectorAll('#viewRemix button, #topbarRight button, .viewtabs button'));
            for (const b of btns) {
                const r = b.getBoundingClientRect();
                if (r.width === 0 || r.height === 0) continue;
                const cs = getComputedStyle(b);
                if (cs.visibility === 'hidden' || cs.display === 'none') continue;
                if (b.scrollWidth > b.clientWidth + 2) {
                    clipIssues.push({
                        id: b.id || '',
                        text: (b.innerText || '').trim().slice(0, 40),
                        scrollWidth: b.scrollWidth,
                        clientWidth: b.clientWidth,
                    });
                }
                for (const svg of b.querySelectorAll('svg')) {
                    const sr = svg.getBoundingClientRect();
                    if (sr.width < 1 || sr.height < 1) {
                        svgIssues.push({ id: b.id || '', text: (b.innerText || '').trim().slice(0, 30) });
                    }
                }
            }

            // Check horizontal overflow on #viewRemix
            const vr = document.querySelector('#viewRemix');
            const hOverflow = vr ? (vr.scrollWidth - vr.clientWidth) : 0;

            // Check topbar pinned controls (#btnTheme & #btnSimpleMode)
            const btnTheme = document.querySelector('#btnTheme');
            const btnSimple = document.querySelector('#btnSimpleMode');
            const themeRect = btnTheme ? btnTheme.getBoundingClientRect() : null;
            const simpleRect = btnSimple ? btnSimple.getBoundingClientRect() : null;

            return {
                clipIssues,
                svgIssues,
                hOverflow,
                themeVisible: !!(themeRect && themeRect.width > 0 && themeRect.height > 0),
                simpleVisible: !!(simpleRect && simpleRect.width > 0 && simpleRect.height > 0),
            };
        }""")
        self.assertEqual(report["clipIssues"], [], f"[{label}] Clipped buttons: {report['clipIssues']}")
        self.assertEqual(report["svgIssues"], [], f"[{label}] Zero-size SVGs: {report['svgIssues']}")
        self.assertLessEqual(report["hOverflow"], 2, f"[{label}] Horizontal overflow in #viewRemix: {report['hOverflow']}px")
        self.assertTrue(report["themeVisible"], f"[{label}] #btnTheme must stay directly visible")
        self.assertTrue(report["simpleVisible"], f"[{label}] #btnSimpleMode must stay directly visible")

    def test_remix_mode_e2e_stacking_and_geometry(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception:
                browser = p.chromium.launch(channel="chrome")
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour','done');")
            page_errors = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(self.url, wait_until="load")
            page.wait_for_function("() => !!(window.HX && HX.remixMode && document.getElementById('app'))", timeout=20000)
            page.wait_for_timeout(400)
            page.evaluate("() => { document.querySelectorAll('dialog[open]').forEach(d => { try { d.close(); } catch (_) {} }); }")
            if page.locator("#noEngine button", has_text="demo song").count() > 0:
                page.locator("#noEngine button", has_text="demo song").first.click()
                page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
            page.wait_for_selector("#tabRemix", timeout=10000)

            # Open Remix Mode in Advanced mode at 1440x900
            page.evaluate("() => { document.querySelectorAll('dialog[open]').forEach(d => { try { d.close(); } catch (_) {} }); if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('advanced'); else document.documentElement.dataset.layoutMode = 'advanced'; }")
            page.wait_for_timeout(200)
            page.evaluate("() => { document.querySelectorAll('dialog[open]').forEach(d => { try { d.close(); } catch (_) {} }); }")
            page.click("#tabRemix")
            page.wait_for_selector("#hxRemixModeRoot", timeout=8000)

            # Ensure placeholder was replaced and vocal harmony guard is checked by default
            self.assertEqual(page.locator("#hxRemixPlaceholder").count(), 0)
            self.assertTrue(page.locator("#rmxKeepVocalHarmonies").is_checked())

            # Hit-test key interactive controls via real elementFromPoint()
            hit_ok = page.evaluate("""() => {
                const ids = [
                    '#rmxSpeedMode button[data-speed="fast"]',
                    '#rmxSpeedMode button[data-speed="slow"]',
                    '#rmxReferenceTrack',
                    '#rmxUseRefDeck',
                    '#rmxBtnGenerate',
                    '#rmxBtnAnalyze',
                    '#rmxGenre',
                    '#rmxVariation',
                    '#rmxKeepVocalHarmonies',
                    '#rmxMatchLevelsFx',
                    '#rmxLoopLength button[data-loop-bars="16"]',
                    '#rmxAddScenes',
                    '#rmxGeneratePads',
                ];
                const bad = [];
                for (const sel of ids) {
                    const el = document.querySelector(sel);
                    if (!el) { bad.push(sel + ':missing'); continue; }
                    el.scrollIntoView({ block: 'center', inline: 'center' });
                    const r = el.getBoundingClientRect();
                    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
                    if (!hit || (hit !== el && !el.contains(hit) && !hit.contains(el))) {
                        bad.push(sel + ':blocked_by_' + (hit ? (hit.id || hit.className || hit.tagName) : 'null'));
                    }
                }
                return bad;
            }""")
            self.assertEqual(hit_ok, [], f"Hit-test failures in Remix Mode: {hit_ok}")

            # Verify Fast Live Performance tier auto-enables Sample Pads & Session Scenes
            page.click('#rmxSpeedMode button[data-speed="fast"]')
            self.assertTrue(page.locator("#rmxGeneratePads").is_checked())
            self.assertTrue(page.locator("#rmxAddScenes").is_checked())
            page.click('#rmxSpeedMode button[data-speed="medium"]')

            # Wave 38/39: Verify Step 1 Cleanup, Generation Policy & Per-Track Override table stay open on edit
            self.assertGreater(page.locator("#rmxCleanupCard").count(), 0)
            self.assertGreater(page.locator("#rmxGenPolicyGrid button[data-policy='sample_only']").count(), 0)
            if page.locator("#rmxTrackOverrides summary").count() > 0:
                page.locator("#rmxTrackOverrides summary").click()
                page.wait_for_selector("#rmxTrackOverrides .rmx-track-sel", timeout=4000)
                page.locator("#rmxTrackOverrides .rmx-track-sel").first.select_option("sample_flip")
                self.assertTrue(page.evaluate("() => !!document.querySelector('#rmxTrackOverrides').open"))

            # Wave 40: Verify Selective Structure-Aware DJ & Transition FX card, toggles, scope & sparsity
            self.assertGreater(page.locator("#rmxSelectiveFxCard").count(), 0)
            stutter_btn = page.locator("#rmxSelectiveFxGrid button[data-sel-fx='stutter_gate']")
            self.assertEqual(stutter_btn.count(), 1)
            stutter_btn.click()
            self.assertEqual(stutter_btn.get_attribute("aria-pressed"), "true")
            page.locator("#rmxFxScope button[data-fx-scope='full_track_master']").click()
            self.assertEqual(page.locator("#rmxFxScope button[data-fx-scope='full_track_master']").get_attribute("aria-pressed"), "true")
            page.locator("#rmxFxSparsity button[data-fx-sparsity='subtle']").click()
            self.assertEqual(page.locator("#rmxFxSparsity button[data-fx-sparsity='subtle']").get_attribute("aria-pressed"), "true")

            self._geometry_audit(page, "1440x900-advanced-remix")
            page.screenshot(path=str(SHOT_DIR / "remix_1440x900_advanced.png"))

            # Stack Remix #1 (Sample Flip / Breakbeat, Keep Existing Structure, Same Length, + Session View Scenes)
            before_tracks = page.evaluate("() => (HX.S.session.tracks || []).length")
            before_scenes = page.evaluate("() => (HX.S.scenes || []).length")

            page.click("#rmxBtnGenerate")
            page.wait_for_selector('#rmxHistoryList [data-remix-version="1"]', timeout=8000)

            # Wave 39: Exercise A/B compare toggle on Remix #1
            ab_btn = page.locator('#rmxHistoryList [data-remix-version="1"] .rmx-ab-btn')
            self.assertEqual(ab_btn.count(), 1)
            ab_btn.click()
            self.assertIn("Orig", ab_btn.inner_text())
            ab_btn.click()
            self.assertIn("R1", ab_btn.inner_text())

            after_v1 = page.evaluate("""() => ({
                tracks: (HX.S.session.tracks || []).length,
                scenes: (HX.S.scenes || []).length,
                hist: HX.remixMode.state.history.slice(),
            })""")
            self.assertGreater(after_v1["tracks"], before_tracks)
            self.assertGreater(after_v1["scenes"], before_scenes)
            v1 = after_v1["hist"][0]
            self.assertEqual(v1["version"], 1)
            self.assertGreater(v1["startBar"], 1)

            # Change genre -> Dubstep, structure -> Re-Arrange, length -> Longer, then stack Remix #2!
            page.click('.rmx-chip[data-genre="dubstep"]')
            page.click('#rmxStructureMode button[data-structure="rearrange_structure"]')
            page.click('#rmxLengthMode button[data-length="longer"]')
            page.click("#rmxBtnGenerate")
            page.wait_for_selector('#rmxHistoryList [data-remix-version="2"]', timeout=8000)

            after_v2 = page.evaluate("""() => ({
                tracks: (HX.S.session.tracks || []).length,
                scenes: (HX.S.scenes || []).length,
                hist: HX.remixMode.state.history.slice(),
            })""")
            self.assertGreater(after_v2["tracks"], after_v1["tracks"])
            self.assertGreater(after_v2["scenes"], after_v1["scenes"])
            v2 = after_v2["hist"][0]
            self.assertEqual(v2["version"], 2)
            self.assertGreater(v2["startBar"], v1["endBar"], "Remix #2 must sit strictly AFTER Remix #1 on the timeline")

            # Capture screenshot with 2 stacked remixes in history
            page.screenshot(path=str(SHOT_DIR / "remix_1440x900_stacked.png"))

            # Switch to Simple mode at 1280x800 and verify geometry + screenshot
            page.set_viewport_size({"width": 1280, "height": 800})
            page.evaluate("() => { document.documentElement.dataset.layoutMode = 'simple'; }")
            page.wait_for_timeout(150)
            self._geometry_audit(page, "1280x800-simple-remix")
            page.screenshot(path=str(SHOT_DIR / "remix_1280x800_simple.png"))

            # Jump to Arrangement & Review views and verify zero errors
            page.set_viewport_size({"width": 1440, "height": 900})
            page.evaluate("() => { HX.setView('arrange'); }")
            page.wait_for_timeout(150)
            page.screenshot(path=str(SHOT_DIR / "arrange_1440x900_after_stack.png"))

            page.evaluate("() => { HX.setView('review'); }")
            page.wait_for_timeout(150)
            page.screenshot(path=str(SHOT_DIR / "review_1440x900.png"))

            self.assertEqual(page_errors, [], f"Uncaught page errors: {page_errors}")
            ctx.close()
            browser.close()


class TestRemixModeSourceAndFocus(unittest.TestCase):
    """Midnight ratchet wave 1 (lane 6): Remix Mode fixes that need no browser.

    - its API calls carry the header the app server reads (X-Hypnomix), not a name nothing checks
    - a scan that could not run says so and never reports a made-up key as the song's
    - Scan and Preview refuse to start while another job is running (a second job cleared `busy` under the first)
    - the full redraw after every option change puts keyboard focus back on the control that had it
    """

    JS = DAW_DIR / "js" / "remix_mode.js"

    def setUp(self):
        self.js = self.JS.read_text(encoding="utf-8")

    def test_api_calls_use_the_header_the_server_checks(self):
        access = (ROOT / "hypnomix" / "app" / "access.py").read_text(encoding="utf-8")
        self.assertIn('headers.get("X-Hypnomix")', access)
        self.assertIn("headers['X-Hypnomix'] = window.HX_TOKEN", self.js)
        self.assertNotIn("headers['X-HX-Token']", self.js)

    def test_a_failed_scan_never_invents_a_key(self):
        scan = self.js[self.js.index("async function scanSong()"):self.js.index("async function previewPlanOnly()")]
        self.assertNotIn("root: 'A#'", scan)
        self.assertNotIn("scale: 'minor',", scan)
        self.assertIn("estimated = true", scan)
        self.assertIn("Audio scan unavailable", scan)

    def test_scan_and_preview_do_not_start_over_a_running_job(self):
        for name in ("scanSong", "previewPlanOnly", "generateAndAddRemix"):
            body = self.js[self.js.index(f"async function {name}()"):]
            first_lines = body.split("\n", 3)[1]
            self.assertIn("if (state.busy) return;", first_lines, name)

    def test_redraw_keeps_keyboard_focus(self):
        import json
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node required")
        self.assertRegex(self.js, r"const keepFocus = focusPathIn\(state\.host\);\s*state\.host\.replaceChildren\(shell\);\s*restoreFocusIn\(state\.host, keepFocus\);")
        start = self.js.index("  function focusPathIn(host) {")
        end = self.js.index("  function mount(host) {")
        script = r"""
var focused = null;
function N(tag, id, type) { this.tagName = tag; this.id = id || ''; this.type = type || ''; this.children = []; this.parentNode = null; this.disabled = false; }
N.prototype.add = function () { for (var i = 0; i < arguments.length; i++) { arguments[i].parentNode = this; this.children.push(arguments[i]); } return this; };
N.prototype.contains = function (n) { for (; n; n = n.parentNode) if (n === this) return true; return false; };
N.prototype.focus = function () { focused = this; };
N.prototype.querySelector = function (sel) {
  var id = sel.slice(1), hit = null;
  (function walk(n) { n.children.forEach(function (c) { if (!hit && c.id === id) hit = c; if (!hit) walk(c); }); })(this);
  return hit;
};
N.prototype.replaceChildren = function () { var self = this; this.children = []; Array.prototype.forEach.call(arguments, function (c) { self.add(c); }); focused = null; };
var document = { get activeElement() { return focused; } };
function build(withExtraRow) {
  var named = new N('INPUT', 'rmxNamed', 'checkbox');
  var plain = new N('INPUT', '', 'checkbox');
  var other = new N('BUTTON', '', 'button');
  var row = new N('DIV').add(new N('SPAN'), plain, other);
  var shell = new N('DIV', 'shell');
  if (withExtraRow) shell.add(new N('P'));
  shell.add(new N('DIV').add(named), row);
  return { shell: shell, named: named, plain: plain, other: other };
}
""" + self.js[start:end] + r"""
var host = new N('SECTION', 'host');
var a = build(false); host.replaceChildren(a.shell);

// 1. a control with an id is found again by its id, even when the tree around it changed
a.named.focus();
var keep = focusPathIn(host); var b = build(true); host.replaceChildren(b.shell); restoreFocusIn(host, keep);
var byId = focused === b.named;

// 2. a control without an id is found again by its place in the tree
host.replaceChildren((a = build(false)).shell); a.plain.focus();
keep = focusPathIn(host); b = build(false); host.replaceChildren(b.shell); restoreFocusIn(host, keep);
var byPath = focused === b.plain;

// 3. when that place now holds a different kind of control, focus is left alone (never a wrong control)
host.replaceChildren((a = build(false)).shell); a.plain.focus();
keep = focusPathIn(host); b = build(true); host.replaceChildren(b.shell); restoreFocusIn(host, keep);
var wrongKind = focused;

// 4. focus outside the view is not touched; a disabled control is not focused
var outside = new N('BUTTON', 'elsewhere'); outside.focus();
var none = focusPathIn(host);
host.replaceChildren((a = build(false)).shell); a.named.focus();
keep = focusPathIn(host); b = build(false); b.named.disabled = true; host.replaceChildren(b.shell); restoreFocusIn(host, keep);
console.log(JSON.stringify({ byId: byId, byPath: byPath, wrongKind: wrongKind === null, none: none === null, disabled: focused === null }));
"""
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.js"
            f.write_text(script, encoding="utf-8")
            r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out, {"byId": True, "byPath": True, "wrongKind": True, "none": True, "disabled": True})


if __name__ == "__main__":
    unittest.main()
