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
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)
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
                browser = p.chromium.launch(channel="chrome")
            except Exception:
                browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")
            page_errors = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(self.url, wait_until="load")
            page.wait_for_function("() => !!(window.HX && HX.remixMode && document.getElementById('app'))", timeout=20000)
            # Wait for initial /api/daw/state boot to settle (on slower Windows CI runners #noEngine
            # can appear >400ms after load and mark #app inert until "demo song" is clicked).
            page.wait_for_function(
                """() => {
                    const app = document.getElementById('app');
                    const ne = document.getElementById('noEngine');
                    const neShown = !!(ne && !ne.hidden && getComputedStyle(ne).display !== 'none');
                    const hasDemoBtn = !!(ne && Array.from(ne.querySelectorAll('button')).some(b => /demo song/i.test(b.textContent || '')));
                    return (app && !app.inert && !neShown) || hasDemoBtn;
                }""",
                timeout=15000,
            )
            page.evaluate("() => { document.querySelectorAll('dialog[open]').forEach(d => { try { d.close(); } catch (_) {} }); }")
            demo_btn = page.locator("#noEngine button:visible", has_text="demo song")
            if demo_btn.count() > 0:
                demo_btn.first.click()
                page.wait_for_function("() => { const a = document.getElementById('app'); return a && a.dataset.mode === 'demo' && !a.inert; }", timeout=15000)
            page.wait_for_selector("#tabRemix", timeout=10000)

            # Open Remix Mode in Advanced mode at 1440x900
            page.evaluate("() => { document.querySelectorAll('dialog[open]').forEach(d => { try { d.close(); } catch (_) {} }); if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('advanced'); else document.documentElement.dataset.layoutMode = 'advanced'; }")
            page.wait_for_timeout(200)
            if page.locator("#noEngine button:visible", has_text="demo song").count() > 0:
                page.locator("#noEngine button:visible", has_text="demo song").first.click()
                page.wait_for_function("() => { const a = document.getElementById('app'); return a && !a.inert; }", timeout=15000)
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
            page.wait_for_selector('#rmxHistoryList [data-remix-version="1"]', timeout=30000)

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

            # Change genre -> Dubstep, verify D3-f 10 dubstep styles ("Bass only, keep my drums" first, full drop opt-in only)
            drums_and_bass = """() => { const p = HX.remixMode.state.prefs;
                return [p.organic_only, p.add_new_drums, p.add_buildups, p.instrument_actions.drums, p.instrument_actions.bass,
                        ...['drums', 'sub_bass', 'synth_bass', 'fx_risers'].map((k) => p.allowed_new_instruments[k])]; }"""
            before_dubstep = page.evaluate(drums_and_bass)
            page.click('.rmx-chip[data-genre="dubstep"]')
            page.wait_for_selector("#rmxDubstepStyleBox", timeout=5000)

            cat_labels = page.locator("#rmxDubstepCatTabs button").all_inner_texts()
            self.assertEqual(len(cat_labels), 2)
            self.assertEqual(cat_labels[0].strip(), "Bass only, keep my drums")
            self.assertIn("Whole new drop", cat_labels[1])
            self.assertEqual(
                page.locator('#rmxDubstepCatTabs button[data-dubstep-cat="bass_only"]').get_attribute("aria-pressed"),
                "true",
            )
            self.assertEqual(page.locator("#rmxDubstepStyleGrid button").count(), 5)
            # Default selected style must be a bass_only style (never a full_drop)
            self.assertEqual(
                page.locator('#rmxDubstepStyleGrid button[aria-pressed="true"]').get_attribute("data-dubstep-cat"),
                "bass_only",
            )
            self._geometry_audit(page, "1440x900-dubstep-bass-only")
            page.screenshot(path=str(SHOT_DIR / "remix_1440x900_dubstep_bass_only.png"))

            # Viewing Whole new drop tab shows all 5 drop styles without auto-opting in until clicked
            page.click('#rmxDubstepCatTabs button[data-dubstep-cat="full_drop"]')
            self.assertEqual(page.locator("#rmxDubstepStyleGrid button").count(), 5)
            self.assertEqual(page.locator('#rmxDubstepStyleGrid button[aria-pressed="true"]').count(), 0)
            # Explicitly opt in to a full-drop style, then switch back to Bass only
            page.click('#rmxDubstepStyleGrid button[data-dubstep-style="drop_melodic_anthem_supersaw"]')
            self.assertEqual(
                page.locator('#rmxDubstepStyleGrid button[data-dubstep-style="drop_melodic_anthem_supersaw"]').get_attribute("aria-pressed"),
                "true",
            )
            self._geometry_audit(page, "1440x900-dubstep-full-drop")
            page.screenshot(path=str(SHOT_DIR / "remix_1440x900_dubstep_full_drop.png"))

            # Narrow viewport (900x800) & 200%-zoom equivalent viewport (720x600) geometry audits + screenshots
            page.set_viewport_size({"width": 900, "height": 800})
            page.wait_for_timeout(120)
            self._geometry_audit(page, "900x800-narrow-dubstep")
            page.screenshot(path=str(SHOT_DIR / "remix_900x800_narrow_dubstep.png"))

            page.set_viewport_size({"width": 720, "height": 600})
            page.wait_for_timeout(120)
            self._geometry_audit(page, "720x600-200pct-dubstep")
            page.screenshot(path=str(SHOT_DIR / "remix_720x600_200pct_dubstep.png"))

            page.set_viewport_size({"width": 1440, "height": 900})
            page.click('#rmxDubstepCatTabs button[data-dubstep-cat="bass_only"]')
            page.click('#rmxStructureMode button[data-structure="rearrange_structure"]')
            page.click('#rmxLengthMode button[data-length="longer"]')
            page.click("#rmxBtnGenerate")
            page.wait_for_selector('#rmxHistoryList [data-remix-version="2"]', timeout=30000)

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

            # A whole new drop replaces drums and bass; the next genre starts from what was set before Dubstep again
            page.click('#rmxDubstepCatTabs button[data-dubstep-cat="full_drop"]')
            page.click('#rmxDubstepStyleGrid button[data-dubstep-style="drop_melodic_anthem_supersaw"]')
            self.assertNotEqual(page.evaluate(drums_and_bass), before_dubstep)
            page.click('.rmx-chip[data-genre="lofi"]')
            self.assertEqual(page.evaluate(drums_and_bass), before_dubstep)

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

            # Dubstep Mode in DJ Mode: the effect knobs keep their full height, the page scrolls instead of squeezing them away
            page.evaluate("() => { HX.setView('dj'); }")
            page.wait_for_timeout(300)
            panel = page.evaluate("""() => {
                const box = document.createElement('div');
                box.style.cssText = 'height:380px;width:1200px';
                document.body.append(box);
                const was = HX.djRackMode;
                HX.djRackMode = 'dubstep';
                HX.dubstep.renderInto(box);
                HX.djRackMode = was;
                const p = box.querySelector('.dub-knobs-panel');
                const out = { seen: p.clientHeight, needs: p.scrollHeight, knobs: p.querySelectorAll('.dj-knob, .dub-knob').length };
                box.remove();
                return out;
            }""")
            self.assertGreater(panel["needs"], 100)
            self.assertGreaterEqual(panel["seen"] + 1, panel["needs"], panel)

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
        self.assertIn("estimated: true", scan)
        self.assertIn("root: '',", scan)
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
            r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(out, {"byId": True, "byPath": True, "wrongKind": True, "none": True, "disabled": True})


def _run_node(script: str):
    """Run a script with node and return the JSON it prints on its last line (None when node is missing)."""
    import json
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        return None
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.js"
        f.write_text(script, encoding="utf-8")
        r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
    if r.returncode != 0:
        raise AssertionError(r.stderr[-2000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


def _between(src: str, start: str, end: str) -> str:
    a = src.index(start)
    return src[a:src.index(end, a)]


class TestRemixModeTimeSignatures(unittest.TestCase):
    """Midnight ratchet wave 2 (lane 6): Remix Mode counted every bar as 4 beats.

    "Jump to bar" and the A/B switch landed on the wrong beat in 3/4, 6/8 and 7/8 (bar 5 of a 3/4 song starts at
    beat 12, not 16), and a remix was placed, numbered and marked from the same wrong count. Bars of the song now
    follow its time signature (and the engine's tempo and meter map when there is one); only the remix engine's
    own sections stay 4 beats a bar, because that is what it writes.
    """

    JS = DAW_DIR / "js" / "remix_mode.js"

    def setUp(self):
        self.js = self.JS.read_text(encoding="utf-8")

    def test_jumps_no_longer_hard_code_four_beats(self):
        for name, nxt in (("async function toggleRemixAB(item)", "async function apiCall"), ("function jumpToBarInArrange(bar)", "function renderTimelineCard()")):
            body = _between(self.js, name, nxt) if nxt in self.js else self.js[self.js.index(name):][:1800]
            self.assertIn("sessionBarToBeat(", body, name)
            self.assertNotRegex(body, r"-\s*1\s*\)\s*\*\s*4\b", name)
        self.assertNotRegex(self.js, r"\(\s*(?:bar|targetBar|startBar)\s*-\s*1\s*\)\s*\*\s*4\b")

    def test_bar_math_follows_the_time_signature(self):
        helpers = _between(self.js, "  function getSession() {", "  function isGeneratedTrack(tr) {")
        out = _run_node(r"""
var HX = { S: { session: { tempo: 120, tracks: [], markers: [], meter: [4, 4] } } };
var window = { HX: HX };
function computeSongEndBeat() { return 0; }
""" + (DAW_DIR / "js" / "song_parts.js").read_text(encoding="utf-8") + helpers + r"""
var out = {};
[[4, 4], [3, 4], [6, 8], [7, 8], [12, 8], [5, 4], [2, 2]].forEach(function (m) {
  HX.S.session.meter = m;
  var b5 = sessionBarToBeat(5), at = sessionBeatToBBT(b5), mid = sessionBeatToBBT(b5 + 1.5);
  out[m.join('/')] = { bpb: beatsPerBar(), bar5: b5, bar1: sessionBarToBeat(1), at: [at.bar, at.beat], mid: [mid.bar, mid.beat],
    bars96: sessionBarsForBeats(96), bars97: sessionBarsForBeats(97), end32: remixEndBar(1, 32), end8at9: remixEndBar(9, 8) };
});
// nonsense signatures fall back to 4/4 instead of dividing by zero
HX.S.session.meter = [0, 0]; out.zero = [beatsPerBar(), sessionBarToBeat(3)];
HX.S.session.meter = null; out.none = [beatsPerBar(), sessionBarToBeat(3)];
HX.S.session.meter = ['x', 4]; out.text = [beatsPerBar(), sessionBarToBeat(3)];
// with the engine's tempo and meter map (here: 4/4 for two bars, then 3/4) the map decides, not the session's one signature
HX.S.session.meter = [4, 4];
HX.grid = {
  get: function () { return {
    barToBeat: function (bar) { return bar <= 3 ? (bar - 1) * 4 : 8 + (bar - 3) * 3; },
    beatToBar: function (b) { return b < 8 ? 1 + b / 4 : 3 + (b - 8) / 3; },
    meterAtBar: function (bar) { return bar < 3 ? { divQ: 1, barQ: 4 } : { divQ: 1, barQ: 3 }; } }; },
  view: function (mb) { return mb; }, music: function (vb) { return vb; } };
var g = sessionBeatToBBT(sessionBarToBeat(5) + 2);
out.map = { bar5: sessionBarToBeat(5), at: [g.bar, g.beat], bars20: sessionBarsForBeats(20) };
console.log(JSON.stringify(out));
""")
        if out is None:
            self.skipTest("node required")
        self.assertEqual(out["4/4"], {"bpb": 4, "bar5": 16, "bar1": 0, "at": [5, 1], "mid": [5, 2.5], "bars96": 24, "bars97": 25, "end32": 32, "end8at9": 16})
        self.assertEqual(out["3/4"], {"bpb": 3, "bar5": 12, "bar1": 0, "at": [5, 1], "mid": [5, 2.5], "bars96": 32, "bars97": 33, "end32": 43, "end8at9": 19})
        # 6/8: a bar is three quarter-note beats, counted as six eighths
        self.assertEqual(out["6/8"], {"bpb": 3, "bar5": 12, "bar1": 0, "at": [5, 1], "mid": [5, 4], "bars96": 32, "bars97": 33, "end32": 43, "end8at9": 19})
        self.assertEqual(out["7/8"]["bpb"], 3.5)
        self.assertEqual(out["7/8"]["bar5"], 14)
        self.assertEqual(out["7/8"]["at"], [5, 1])
        self.assertEqual(out["7/8"]["mid"], [5, 4])
        self.assertEqual(out["7/8"]["bars96"], 28)            # 96 / 3.5 = 27.4 bars -> the 28th bar holds the end
        self.assertEqual(out["12/8"]["bar5"], 24)
        self.assertEqual(out["5/4"]["bar5"], 20)
        self.assertEqual(out["2/2"]["bar5"], 16)
        self.assertEqual((out["zero"], out["none"], out["text"]), ([4, 8], [4, 8], [4, 8]))
        self.assertEqual(out["map"], {"bar5": 14, "at": [5, 3], "bars20": 6})     # bars 1-2 are 8 beats, bars 3-6 are 12

    def test_a_remix_is_placed_and_marked_from_the_same_bar_count(self):
        # where a remix starts, where its markers go and where "jump" lands all come from one helper
        for fn in ("function appendMockArrangementAndScenes(", "async function applyLiveEngineStemsAndScenes("):
            body = self.js[self.js.index(fn):][:2600]
            self.assertIn("sessionBarToBeat(startBar)", body, fn)
        self.assertIn("const endBar = sessionBarsForBeats(Math.max(maxBeat - TAIL_BEATS, maxBeat / 2));", self.js)
        self.assertNotIn("Math.ceil(maxBeat / 4)", self.js)


@unittest.skipUnless(_has_playwright(), "playwright not installed")
class TestRemixModeTimeSignaturesBrowser(unittest.TestCase):
    """The same, in the running app: the playhead really lands on the bar line."""

    @classmethod
    def setUpClass(cls):
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.url = cls.srv.base + "/daw/"

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def test_jump_and_ab_land_on_the_bar_line_in_every_time_signature(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome")
            except Exception:
                browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")
            page_errors = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.goto(self.url, wait_until="load")
            page.wait_for_function("() => !!(window.HX && HX.remixMode && document.getElementById('app'))", timeout=20000)
            page.wait_for_timeout(400)
            page.evaluate("() => { document.querySelectorAll('dialog[open]').forEach(d => { try { d.close(); } catch (_) {} }); }")
            if page.locator("#noEngine button", has_text="demo song").count() > 0:
                page.locator("#noEngine button", has_text="demo song").first.click()
                page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
            page.wait_for_timeout(300)

            got = page.evaluate("""async () => {
              const out = {};
              for (const m of [[4, 4], [3, 4], [6, 8], [7, 8]]) {
                HX.S.session.meter = m; HX.emit('session-light');
                const R = HX.remixMode, key = m.join('/');
                HX.locate(0);
                R.jumpToBarInArrange(5);
                const jump = HX.pos(), view = HX.S.ui.view;
                // the ruler agrees: the beat the jump landed on is the start of bar 5
                const tm = HX.grid.get(); const ruler = HX.grid.view(tm.barToBeat(5));
                const item = { version: 77, startBar: 9, placementMode: 'append' };
                await R.toggleRemixAB(item);            // B -> A: back to the original at bar 1
                const a = HX.pos();
                await R.toggleRemixAB(item);            // A -> B: the remix at its start bar
                const b = HX.pos();
                out[key] = { bpb: R.beatsPerBar(), jump, ruler, view, a, b, bar9: R.sessionBarToBeat(9), bbt: R.sessionBeatToBBT(jump), end: R.remixEndBar(9, 8) };
              }
              HX.S.session.meter = [4, 4]; HX.emit('session-light');
              return out;
            }""")
            ctx.close()
            browser.close()

        self.assertEqual(page_errors, [])
        want = {"4/4": (4, 16, 32, 16), "3/4": (3, 12, 24, 19), "6/8": (3, 12, 24, 19), "7/8": (3.5, 14, 28, 18)}
        for key, (bpb, bar5, bar9, end) in want.items():
            g = got[key]
            self.assertEqual(g["bpb"], bpb, key)
            self.assertAlmostEqual(g["jump"], bar5, places=4, msg=f"{key}: jump to bar 5")
            self.assertAlmostEqual(g["ruler"], bar5, places=4, msg=f"{key}: the ruler's bar 5")
            self.assertEqual(g["view"], "arrange", key)
            self.assertAlmostEqual(g["a"], 0, places=4, msg=f"{key}: A = the original from bar 1")
            self.assertAlmostEqual(g["b"], bar9, places=4, msg=f"{key}: B = the remix at bar 9")
            self.assertAlmostEqual(g["bar9"], bar9, places=4, msg=key)
            self.assertEqual(g["bbt"], {"bar": 5, "beat": 1}, key)
            self.assertEqual(g["end"], end, f"{key}: an 8-bar (32-beat) remix from bar 9 ends in bar {end}")


class TestCreativeToolsAudioAndMeterSource(unittest.TestCase):
    """Midnight ratchet wave 2 (lane 6): Step Sequencer, Chord Pads, Groove Drummer and Arranger, without a browser.

    Safari 15.6 parks a Web Audio context as "interrupted" (a call, the lid, another app taking the output), not
    only "suspended"; the three tools woke it from "suspended" alone, so they stayed silent afterwards. A context
    that was closed is replaced, and a resume() the browser refuses no longer raises an unhandled rejection.
    """

    JS_DIR = DAW_DIR / "js"

    FAKE_AUDIO = r"""
var made = [], rejections = 0;
process.on('unhandledRejection', function () { rejections++; });
function FakeCtx() { this.state = FakeCtx.startState; this.sampleRate = 48000; this.currentTime = 0; this.resumed = 0; this.suspended = 0; made.push(this); }
FakeCtx.startState = 'running'; FakeCtx.rejectResume = false;
FakeCtx.prototype.resume = function () { this.resumed++; if (FakeCtx.rejectResume) return Promise.reject(new Error('not allowed')); this.state = 'running'; return Promise.resolve(); };
FakeCtx.prototype.suspend = function () { this.suspended++; var self = this; return Promise.resolve().then(function () { self.state = 'suspended'; }); };
FakeCtx.prototype.createBuffer = function (ch, len) { return { sampleRate: 48000, length: len, getChannelData: function () { return new Float32Array(len); } }; };
var window = { AudioContext: FakeCtx };
"""

    def read(self, name):
        return (self.JS_DIR / name).read_text(encoding="utf-8")

    def test_step_sequencer_wakes_an_interrupted_context_and_replaces_a_closed_one(self):
        js = self.read("step_sequencer.js")
        block = _between(js, "  let audioCtx = null;", "  /* one buffer of noise per drum length")
        out = _run_node(self.FAKE_AUDIO + block + r"""
var out = {};
var c = ensureAudio(); out.first = [made.length, c.resumed];
c.state = 'interrupted'; ensureAudio(); out.interrupted = [c.resumed, c.state];
c.state = 'suspended'; ensureAudio(); out.suspended = c.resumed;
c.state = 'running'; ensureAudio(); out.running = c.resumed;
c.state = 'closed'; var d = ensureAudio(); out.closed = [made.length, d !== c, c.resumed, window.__hxSharedAudioCtx === d];
FakeCtx.rejectResume = true; d.state = 'interrupted'; ensureAudio();
setTimeout(function () { out.rejections = rejections; console.log(JSON.stringify(out)); }, 20);
""")
        if out is None:
            self.skipTest("node required")
        self.assertEqual(out, {"first": [1, 0], "interrupted": [1, "running"], "suspended": 2, "running": 2, "closed": [2, True, 2, True], "rejections": 0})
        self.assertIn("ctx.state === 'running'", _between(js, "  function stepPlayback() {", "  function startPlay"), "no hits are queued while the device is asleep")

    def test_chord_pads_wake_an_interrupted_context_and_a_suspend_that_has_not_landed(self):
        js = self.read("chord_pads.js")
        block = _between(js, "  function ensureAudio() {", "  function stopActiveVoices() {")
        out = _run_node(self.FAKE_AUDIO + "var audioCtx = null, audioSleeping = false;\n" + block + r"""
var out = {};
var c = ensureAudio(); out.first = c.resumed;
c.state = 'interrupted'; ensureAudio(); out.interrupted = [c.resumed, c.state];
// our own suspend() is still on its way (the context still reads "running"): a new chord must wake it again
restAudio(); out.pending = [c.suspended, c.state, audioSleeping];
ensureAudio(); out.wokenWhilePending = c.resumed;
FakeCtx.rejectResume = true; c.state = 'interrupted'; ensureAudio();
setTimeout(function () { out.rejections = rejections; console.log(JSON.stringify(out)); }, 20);
""")
        if out is None:
            self.skipTest("node required")
        self.assertEqual(out, {"first": 0, "interrupted": [1, "running"], "pending": [1, "running", True], "wokenWhilePending": 2, "rejections": 0})

    def test_groove_drummer_wakes_an_interrupted_context_and_never_schedules_in_the_past(self):
        js = self.read("groove_drummer.js")
        block = _between(js, "  function ensureAudioCtx() {", "  // Every start/stop of the preview bumps this")
        hit = _between(js, "  function scheduleStudioHit(ctx, dest, pitch, when, vel) {", "  async function previewGrooveAndTurnaround() {")
        out = _run_node(self.FAKE_AUDIO + "var audioCtx = null, noiseBuffer = null, activeNodes = [], activeOpenHatGain = null;\n"
                        "function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }\n" + block + hit + r"""
var out = {};
var c = ensureAudioCtx(); out.first = c.resumed;
c.state = 'interrupted'; ensureAudioCtx(); out.interrupted = [c.resumed, c.state];
c.state = 'closed'; var d = ensureAudioCtx(); out.closed = [made.length, d !== c];
FakeCtx.rejectResume = true; d.state = 'interrupted'; ensureAudioCtx();

// a hit pushed before "now" (humanized first note, a context that has only just started)
var times = [];
function param() { return { setValueAtTime: function (v, t) { if (!(t >= 0) || !isFinite(v)) throw new RangeError('bad time ' + t); times.push(t); }, exponentialRampToValueAtTime: function (v, t) { if (!(t >= 0)) throw new RangeError('bad ramp ' + t); times.push(t); }, setTargetAtTime: function (v, t) { times.push(t); } }; }
function node() { return { frequency: param(), gain: param(), connect: function () {}, start: function (t) { if (!(t >= 0)) throw new RangeError('bad start ' + t); times.push(t); }, stop: function (t) { times.push(t); }, type: '', buffer: null }; }
var ctx = { currentTime: 0.5, createOscillator: node, createGain: node, createBufferSource: node, createBiquadFilter: node };
var threw = [];
[36, 37, 38, 42, 46, 49, 45].forEach(function (pitch) {
  [-0.02, NaN, undefined].forEach(function (when) { try { scheduleStudioHit(ctx, {}, pitch, when, pitch === 37 ? NaN : 100); } catch (e) { threw.push(pitch + ':' + e.message); } });
});
out.threw = threw; out.earliest = Math.min.apply(null, times); out.scheduled = times.length > 20;
setTimeout(function () { out.rejections = rejections; console.log(JSON.stringify(out)); }, 20);
""")
        if out is None:
            self.skipTest("node required")
        self.assertEqual(out, {"first": 0, "interrupted": [1, "running"], "closed": [2, True], "threw": [], "earliest": 0.5, "scheduled": True, "rejections": 0})

    def test_groove_drummer_preview_is_cancelled_by_a_generation_token(self):
        js = self.read("groove_drummer.js")
        body = _between(js, "  async function previewGrooveAndTurnaround() {", "  /* ── Session Clip Discovery")
        self.assertIn("if (state.auditioning || state.auditionPending) {", body)
        self.assertIn("const gen = ++auditionGen;", body)
        self.assertIn("if (gen !== auditionGen || !state.open) return;", body)
        self.assertLess(body.index("if (gen !== auditionGen || !state.open) return;"), body.index("ctx.createGain()"), "checked before any sound is scheduled")
        self.assertIn("auditionGen++;", _between(js, "  function stopAudition() {", "  function scheduleStudioHit("))

    def test_step_sequencer_and_arranger_count_bars_by_the_time_signature(self):
        seq = self.read("step_sequencer.js")
        arr = self.read("arranger.js")
        self.assertNotIn("S.session.meter.num", seq, "the session's meter is [beats, note value], not an object")
        out = _run_node("var HX = { S: { session: {} } }; var S = HX.S;\n"
                        + _between(seq, "  function sessionMeter() {", "  async function printToMidiClip() {")
                        + _between(arr, "  function sessionBpb() {", "  function candidateTracks() {") + r"""
var out = {};
[[4, 4], [3, 4], [6, 8], [7, 8], [12, 8], [2, 2], [5, 4], [9, 8], [0, 4], ['x', 'y'], [33, 4]].forEach(function (m) {
  S.session.meter = m; var s = sessionMeter(); out[m.join('/')] = [s.bpb, s.perQuarter, sessionBpb()];
});
S.session.meter = undefined; out.none = [sessionMeter().bpb, sessionBpb()];
console.log(JSON.stringify(out));
""")
        if out is None:
            self.skipTest("node required")
        self.assertEqual(out, {
            "4/4": [4, 1, 4], "3/4": [3, 1, 3], "6/8": [3, 2, 3], "7/8": [3.5, 2, 7], "12/8": [6, 2, 6], "2/2": [4, 0.5, 4],
            "5/4": [5, 1, 5], "9/8": [4.5, 2, 9], "0/4": [4, 1, 4], "x/y": [4, 1, 4], "33/4": [33, 1, 4], "none": [4, 4],
        })

    def test_looper_css_sizes_the_deck_without_container_queries(self):
        css = (DAW_DIR / "css" / "looper_view.css").read_text(encoding="utf-8")
        grid = _between(css, "\n.lp-grid {", "}")
        self.assertIn("repeat(auto-fit, minmax(", grid)
        self.assertNotIn("repeat(4,", grid)
        self.assertNotRegex(css, r"@media \(max-width: (1024|560)px\) \{\s*\.lp-grid \{")
        row = _between(css, "\n.lp-ctl-row {", "}")
        self.assertIn("display: flex", row)
        self.assertIn("flex-wrap: wrap", row)
        btn = _between(css, "\n.lp-ctl-row > .lp-ctl-btn {", "}")
        self.assertIn("min-width: max-content", btn)
        # neither rule sits inside a container query (Safari 15.6 would drop it)
        for rule in ("\n.lp-grid {", "\n.lp-ctl-row {", "\n.lp-ctl-row > .lp-ctl-btn {"):
            before = css[:css.index(rule)]
            self.assertEqual(before.count("{"), before.count("}"), f"{rule.strip()} must be a top-level rule")


if __name__ == "__main__":
    unittest.main()
