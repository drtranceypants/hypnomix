"""Real-browser UI geometry, stacking-context hit-test, and SVG visibility checks for HypnoDAW.

Catches visual regressions that Node DOM mocks and CSS regexes cannot detect:
  1. Button/pill text overflow (scrollWidth > clientWidth + 2), e.g. #asTalkCta squeezed to 22px.
  2. Collapsed 0x0 SVGs inside visible buttons (e.g. #asTalkCta / #asSpeakBtn missing dimensions).
  3. Pairwise bounding-box collisions between sibling controls in the Assistant bar.
  4. Stacking-context clipping of opened More/dropdown popovers (e.g. .rv-bar covering .topbar popovers),
     verified with real document.elementFromPoint() hit-testing on every visible popover item.
  5. Compact #btnSimpleMode sizing and direct visibility of #btnTheme on #topbarRight at 1280x800 & 1440x900.
  6. Safari 15.6 (macOS 12): the solid fallback lines written before color-mix() really apply on a browser that does
     not know the function (simulated by serving the page with the function renamed).

Static CSS/JS invariants always run unconditionally. Real-Chrome Playwright geometry assertions run
automatically whenever Playwright + Chrome are installed (without needing the native audio engine).
"""
from __future__ import annotations

import functools
import http.server
import json
import re
import shutil
import subprocess
import threading
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
APP_CSS = DAW_DIR / "css" / "app.css"
SIMPLE_CSS = DAW_DIR / "css" / "simple_mode.css"
LIVE_PARITY_CSS = DAW_DIR / "css" / "live_parity.css"
ASSISTANT_JS = DAW_DIR / "js" / "assistant.js"
INDEX_HTML = DAW_DIR / "index.html"


def _playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


class DawUiGeometryStaticInvariants(unittest.TestCase):
    """Fast unconditional guards that run in every CI environment."""

    def test_assistant_svg_and_talk_cta_rules(self) -> None:
        js = ASSISTANT_JS.read_text(encoding="utf-8")
        css = APP_CSS.read_text(encoding="utf-8")
        # svg() helper must declare explicit width & height so WebKit/Safari flex layouts never collapse it to 0x0
        self.assertIn("s.setAttribute('width', '13')", js)
        self.assertIn("s.setAttribute('height', '13')", js)
        # .as-float-btn.as-talk-cta must override .as-float-btn's fixed 22px width
        self.assertIn(".as-float-btn.as-talk-cta", css)
        self.assertIn("width: auto;", css[css.index(".as-float-btn.as-talk-cta"):css.index(".as-float-btn.as-talk-cta") + 220])
        self.assertIn(".as-float-btn svg", css)

    def test_topbar_stacks_above_review_bar(self) -> None:
        css = APP_CSS.read_text(encoding="utf-8")
        import re
        m_top = re.search(r"^\.topbar\s*\{[^}]*z-index:\s*(\d+)", css, re.M)
        m_rv = re.search(r"^\.rv-bar\s*\{[^}]*z-index:\s*(\d+)", css, re.M)
        m_app = re.search(r"^\.appbar\s*\{[^}]*z-index:\s*(\d+)", css, re.M)
        self.assertIsNotNone(m_top, ".topbar must declare z-index")
        self.assertIsNotNone(m_rv, ".rv-bar must declare z-index")
        self.assertIsNotNone(m_app, ".appbar must declare z-index")
        assert m_top and m_rv and m_app
        z_top, z_rv, z_app = int(m_top.group(1)), int(m_rv.group(1)), int(m_app.group(1))
        self.assertGreater(z_top, z_rv, f".topbar z-index ({z_top}) must exceed .rv-bar ({z_rv}) so topbar popovers are never clipped in Review mode")
        self.assertGreater(z_app, z_top, f".appbar z-index ({z_app}) must exceed .topbar ({z_top}) so appbar menus paint above topbar")

    def test_floating_info_view_hidden_by_default_and_in_simple_mode(self) -> None:
        lp = LIVE_PARITY_CSS.read_text(encoding="utf-8")
        sm = SIMPLE_CSS.read_text(encoding="utf-8")
        self.assertIn(".hx-info-view:not(.open)", lp)
        closed_rule = lp[lp.index(".hx-info-view:not(.open)"):lp.index(".hx-info-view:not(.open)") + 120]
        self.assertIn("display: none;", closed_rule)
        toggle_rule = lp[lp.index(".hx-iv-toggle"):lp.index(".hx-iv-toggle") + 220]
        self.assertIn("white-space: nowrap;", toggle_rule)
        self.assertIn(':root[data-layout-mode="simple"] .hx-info-view', sm)
        self.assertIn("display: none !important;", sm[sm.index(':root[data-layout-mode="simple"] .hx-info-view'):sm.index(':root[data-layout-mode="simple"] .hx-info-view') + 120])

    def test_theme_button_pinned_and_ordered_before_overflow_items(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        right = html[html.index('id="topbarRight"'):html.index('<div class="transport')]
        self.assertIn('id="btnTheme"', right)
        self.assertLess(right.index('id="btnTheme"'), right.index('id="btnCaptureMidi"'))
        self.assertLess(right.index('id="btnTheme"'), right.index('id="btnTour"'))

    def test_focus_engine_post_uses_status_not_state(self) -> None:
        from hypnomix.app import daw

        code, body = daw.handle_post("/api/daw/focus-engine", {})
        self.assertEqual(code, 200)
        self.assertTrue(body.get("ok"))
        self.assertIn("pid", body)
        self.assertIn("focused", body)

    def test_carry_live_review_to_snapshot_updates_scan_dir_for_apply(self) -> None:
        import json
        import tempfile
        from hypnomix.app import dawreview
        from hypnomix.workflow.scan import safe_output_dir

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sess_dir = root / "Song"
            sess_dir.mkdir()
            orig_sess = sess_dir / "Song.ardour"
            orig_sess.write_text("<Session/>", encoding="utf-8")
            out_sess = sess_dir / "Song (HypnoMix 2).ardour"
            out_sess.write_text("<Session/>", encoding="utf-8")

            scan_root = root / "scans"
            src_dir = scan_root / "Song (DAW)"
            src_dir.mkdir(parents=True)
            (src_dir / "live-applied.json").write_text(json.dumps({"rec-1": {"applied": True}}), encoding="utf-8")
            (src_dir / "scan.json").write_text(
                json.dumps({"set": str(orig_sess), "scan_dir": str(src_dir.resolve())}),
                encoding="utf-8",
            )
            (src_dir / "findings.json").write_text(json.dumps({"set": str(orig_sess), "findings": []}), encoding="utf-8")

            class _FakeSrv:
                @staticmethod
                def work():
                    return scan_root

                @staticmethod
                def safe(name):
                    return name

            dawreview._carry_live_review_to_snapshot(_FakeSrv, src_dir, out_sess)
            dst_dir = dawreview.scan_folder(_FakeSrv, out_sess)
            self.assertTrue((dst_dir / "scan.json").is_file())
            carried = json.loads((dst_dir / "scan.json").read_text(encoding="utf-8"))
            self.assertEqual(carried["scan_dir"], str(dst_dir.resolve()))
            self.assertEqual(carried["set"], str(out_sess))
            target_dir, redirected = safe_output_dir(dst_dir, out_sess.parent, "fixed")
            self.assertIsNone(redirected, f"carried snapshot scan must not be rejected as copied/moved: {redirected}")
            self.assertEqual(target_dir, out_sess.parent)

    def test_heal_hypnomix_plugin_signatures_exists_and_returns_list(self) -> None:
        import tempfile
        from hypnomix.app import daw

        with tempfile.TemporaryDirectory() as td:
            res = daw.heal_hypnomix_plugin_signatures(dirs=[Path(td)])
            self.assertIsInstance(res, list)
            self.assertEqual(res, [])

    def test_wave2_lane1_start_screen_minimize_and_modal_rules(self) -> None:
        """Source guards for the start-screen button, the Assistant's minimize rules, the solo outline and the
        dialogs that block page shortcuts. The real-browser checks below and in
        tests/test_browser_chaos_and_perf_v170.py prove the behaviour; these catch a revert on a machine without a browser."""
        import re
        app_js = (DAW_DIR / "js" / "app.js").read_text(encoding="utf-8")
        util_js = (DAW_DIR / "js" / "util.js").read_text(encoding="utf-8")
        css = APP_CSS.read_text(encoding="utf-8")
        # no mkBtn call passes two classes with a space in one string again, and mkBtn itself turns spaces into dots
        calls = re.findall(r"mkBtn\(\s*'(?:[^'\\]|\\.)*'\s*,\s*'([^']*)'", app_js)
        self.assertGreater(len(calls), 8, "mkBtn calls not found: has the start screen moved?")
        self.assertEqual([c for c in calls if re.search(r"\s", c)], [], "a mkBtn class list written with a space")
        self.assertIn("'primary.noeng-hero-btn'", app_js)
        mk = app_js[app_js.index("const mkBtn = "):app_js.index("const mkBtn = ") + 400]
        self.assertIn(r".split(/[\s.]+/)", mk)
        # minimized wins over both window modes of the Assistant
        self.assertIn(".app.dock-min .assistant { display: none !important; }", css)
        self.assertIn(".app.ai-float:not(.dock-min) .assistant {", css)
        self.assertNotIn(".app.ai-float .assistant {", css)
        self.assertIn('html #app[data-mode="noengine"].as-floating > .assistant', css)
        self.assertIn("app.classList.remove('ai-float')", app_js[app_js.index("['toggleBottom', 'toggleDock'"):app_js.index("['toggleBottom', 'toggleDock'") + 900])
        # a group with a soloed track inside it has a real rule, not only an inline style
        self.assertRegex(css, r"\.tog\.s\.solo-inside:not\(\.on\)\s*\{[^}]*box-shadow:\s*inset 0 0 0 2px")
        # Remote Support / Open Existing Session and the Chord Track's dialogs block the page's shortcuts
        modal = util_js[util_js.index("const MODAL_SEL_NO_PICKER"):util_js.index("HX.onlyChordPickerOpen")]
        for sel in (".hx-open-ov:not([hidden])", ".ct-dlg-back:not([hidden])", ".ct-pop:not([hidden])"):
            self.assertIn(sel, modal)
        # the import bar keeps going through failed progress checks, and is a progress bar to a screen reader
        self.assertIn("IMPORT_POLL_MAX_ERRORS = 5", app_js)
        self.assertIn("role: 'progressbar'", app_js)
        self.assertIn("'aria-valuenow'", app_js)

    def test_color_mix_fallback_shim_is_in_the_page_head_before_the_app_scripts(self) -> None:
        """A color-mix() declaration that also holds var() is not dropped by Safari 15 when the sheet is read: it beats
        the fallback line, then fails. The head script takes those declarations out on such a browser."""
        html = INDEX_HTML.read_text(encoding="utf-8")
        shim = html.find("window.HX_stripColorMix = strip;")
        self.assertGreater(shim, 0, "index.html must carry the color-mix() fallback shim")
        self.assertLess(html.rfind('<link rel="stylesheet"', 0, html.find("</head>")), shim, "the shim must run after every stylesheet link")
        self.assertLess(shim, html.find('<script src="js/util.js">'), "the shim must run before the app scripts")
        self.assertIn("CSS.supports('color', FN + 'in srgb, red, blue)')", html, "browsers that know color-mix() must leave the shim at once")
        self.assertIn("if (has && !force) return;", html)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_color_mix_fallback_shim_strips_every_stylesheet_cleanly(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        start = html.find("/* Safari 15 (macOS 12) has no color-mix().")
        self.assertGreater(start, 0)
        code = html[start:html.find("</script>", start)]
        js = (
            "const fs = require('fs'), path = require('path');\n"
            "const win = { CSS: { supports: () => true } };\n"
            "const strip = new Function('window', 'document', 'location', 'CSS', process.argv[1] + '; return window.HX_stripColorMix;')"
            "(win, {}, { search: '' }, win.CSS);\n"
            "const dir = process.argv[2]; const out = { files: 0, removed: 0, bad: [] };\n"
            "const cnt = (s, ch) => s.split(ch).length - 1;\n"
            "for (const f of fs.readdirSync(dir).filter(f => f.endsWith('.css'))) {\n"
            "  const css = fs.readFileSync(path.join(dir, f), 'utf8');\n"
            "  const res = strip(css);\n"
            "  if (!css.includes('color-mix(')) { if (res !== css) out.bad.push(f + ': changed a sheet with no color-mix()'); continue; }\n"
            "  out.files++;\n"
            "  const nc = css.replace(/\\/\\*[\\s\\S]*?\\*\\//g, '');\n"
            "  out.removed += (nc.match(/color-mix\\(/g) || []).length;\n"
            "  if ((res.replace(/@supports[^{]*\\{/g, '').match(/color-mix\\(/g) || []).length) out.bad.push(f + ': color-mix() left behind');\n"
            "  if (cnt(res, '{') !== cnt(nc, '{') || cnt(res, '}') !== cnt(nc, '}')) out.bad.push(f + ': braces no longer balance');\n"
            "}\n"
            "const t = strip('.a{color:red;color:color-mix(in srgb,var(--x) 20%,red)}.b{background:url(\"data:x;y}z\");border:1px solid red;border-color:color-mix(in srgb,red,blue) !important}@supports (color: color-mix(in srgb, red, blue)){.c{top:0}}');\n"
            "out.sample = t;\n"
            "console.log(JSON.stringify(out));\n"
        )
        proc = subprocess.run(["node", "-e", js, code, str(DAW_DIR / "css")], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["bad"], [], out)
        self.assertGreater(out["files"], 5, out)
        self.assertGreater(out["removed"], 100, out)
        self.assertEqual(
            out["sample"],
            '.a{color:red;}.b{background:url("data:x;y}z");border:1px solid red;}@supports (color: color-mix(in srgb, red, blue)){.c{top:0}}',
        )


class FirstPaintFailSafe(unittest.TestCase):
    def test_head_script_lifts_the_dock_stand_in_after_load(self) -> None:
        """review R9: the head script must not rely on js/layout_mode.js alone to lift as-dock-pending."""
        html = INDEX_HTML.read_text(encoding="utf-8")
        head = html[:html.index("</head>")]
        m = re.search(r"addEventListener\('load'[\s\S]{0,200}?classList\.remove\('as-dock-pending'\)", head)
        self.assertIsNotNone(m, "index.html's head script needs a fail-safe that lifts as-dock-pending after load")


@unittest.skipUnless(_playwright_available(), "playwright not installed in this Python environment")
class DawUiGeometryBrowserChecks(unittest.TestCase):
    """Real-Chrome geometry, overflow, SVG visibility, and popover hit-test assertions."""

    @classmethod
    def setUpClass(cls) -> None:
        class _Quiet(http.server.SimpleHTTPRequestHandler):
            protocol_version = "HTTP/1.1"   # keep connections open: the page loads dozens of files

            def log_message(self, *args):
                pass

        handler = functools.partial(_Quiet, directory=str(DAW_DIR))
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)  # threaded: Chromium opens spare connections that would stall a one-at-a-time server
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "httpd", None):
            cls.httpd.shutdown()
            cls.httpd.server_close()

    def test_assistant_bar_and_topbar_geometry_across_modes_and_widths(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                for vw, vh in ((1440, 900), (1280, 800)):
                    ctx = browser.new_context(viewport={"width": vw, "height": vh})
                    page = ctx.new_page()
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && document.getElementById('assistant')", timeout=15000)
                    page.evaluate("() => { localStorage.setItem('hx.tourPrompted', '1'); document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove()); }")

                    for mode in ("simple", "advanced"):
                        page.evaluate(
                            f"() => {{ if (HX.layoutMode) HX.layoutMode.set('{mode}'); if (HX.setView) HX.setView('review'); if (HX.reflowToolbars) HX.reflowToolbars(); }}"
                        )
                        page.wait_for_timeout(180)
                        page.evaluate("() => { document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove()); }")

                        res = page.evaluate("""() => {
                            const vis = el => {
                                if (!el || el.hidden) return false;
                                const cs = getComputedStyle(el);
                                if (cs.display === 'none' || cs.visibility === 'hidden') return false;
                                const r = el.getBoundingClientRect();
                                return r.width > 0 || r.height > 0;
                            };

                            // 1. Assistant bar buttons: no text clipping, no 0x0 SVGs, no sibling overlaps
                            const asEl = document.getElementById('assistant');
                            const asBtns = Array.from(asEl.querySelectorAll('button')).filter(vis);
                            const asClipped = [];
                            const asZeroSvg = [];
                            for (const b of asBtns) {
                                if (b.scrollWidth > b.clientWidth + 2) {
                                    asClipped.push({ id: b.id || b.className, sw: b.scrollWidth, cw: b.clientWidth, txt: (b.textContent||'').trim() });
                                }
                                for (const s of b.querySelectorAll('svg')) {
                                    const sr = s.getBoundingClientRect();
                                    if (sr.width < 8 || sr.height < 8) {
                                        asZeroSvg.push({ id: b.id || b.className, w: sr.width, h: sr.height });
                                    }
                                }
                            }
                            const asControls = asBtns.filter(b => !b.classList.contains('split-pill')).map(b => ({ id: b.id || b.className, r: b.getBoundingClientRect() }));
                            const inBox = asEl.querySelector('.as-input .box');
                            if (inBox && vis(inBox)) asControls.push({ id: 'as-input-box', r: inBox.getBoundingClientRect() });
                            const asOverlaps = [];
                            for (let i = 0; i < asControls.length; i++) {
                                for (let j = i + 1; j < asControls.length; j++) {
                                    const a = asControls[i], b = asControls[j];
                                    if ((a.id === 'asVoiceBtn' && b.id === 'as-input-box') || (b.id === 'asVoiceBtn' && a.id === 'as-input-box')) continue;
                                    const ox = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
                                    const oy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
                                    if (ox > 1 && oy > 1) asOverlaps.push([a.id, b.id, Math.round(ox), Math.round(oy)]);
                                }
                            }

                            // 2. TopbarRight: #btnTheme visible on bar, #btnSimpleMode compact, all view tabs visible
                            const topRight = document.getElementById('topbarRight');
                            const btnTheme = document.getElementById('btnTheme');
                            const btnSimple = document.getElementById('btnSimpleMode');
                            const themeOnBar = !!(btnTheme && btnTheme.parentElement === topRight && vis(btnTheme));
                            const simpleW = btnSimple ? Math.round(btnSimple.getBoundingClientRect().width) : 0;
                            const visibleViews = Array.from(document.querySelectorAll('#viewTabs button[data-view]'))
                                .filter(vis)
                                .map(b => b.dataset.view);

                            // 3. TopbarRight More popover hit-test in Review mode
                            const moreBtn = topRight.querySelector('.hx-more-btn');
                            const morePop = topRight.querySelector('.hx-more-pop');
                            const blockedMoreItems = [];
                            if (moreBtn && vis(moreBtn) && morePop) {
                                moreBtn.click();
                                for (const el of Array.from(morePop.children).filter(vis)) {
                                    const er = el.getBoundingClientRect();
                                    const cx = er.left + er.width / 2;
                                    const cy = er.top + er.height / 2;
                                    const hit = document.elementFromPoint(cx, cy);
                                    if (!hit || (!morePop.contains(hit) && hit !== morePop)) {
                                        blockedMoreItems.push({ id: el.id, hit: hit ? (hit.id || hit.className) : null });
                                    }
                                }
                                moreBtn.click();
                            }
                            // 4. Floating #hxInfoView must never appear unprompted (hover tooltips already cover controls)
                            const infoBox = document.getElementById('hxInfoView');
                            const infoVisible = !!(infoBox && vis(infoBox));
                            return { asClipped, asZeroSvg, asOverlaps, themeOnBar, simpleW, visibleViews, blockedMoreItems, infoVisible };
                        }""")

                        ctx_msg = f"vp={vw}x{vh} mode={mode} view=review"
                        self.assertEqual(res["asClipped"], [], f"{ctx_msg}: assistant buttons clipped: {res['asClipped']}")
                        self.assertEqual(res["asZeroSvg"], [], f"{ctx_msg}: assistant SVGs collapsed: {res['asZeroSvg']}")
                        self.assertEqual(res["asOverlaps"], [], f"{ctx_msg}: assistant controls overlapped: {res['asOverlaps']}")
                        self.assertTrue(res["themeOnBar"], f"{ctx_msg}: #btnTheme must stay directly visible on #topbarRight")
                        self.assertFalse(res["infoVisible"], f"{ctx_msg}: floating #hxInfoView pill must stay hidden by default")
                        for v in ("arrange", "session", "mixer", "review", "dj", "looper", "remix"):
                            self.assertIn(v, res["visibleViews"], f"{ctx_msg}: view tab '{v}' must remain visible in #viewTabs")
                        max_simple = 72 if mode == "simple" else 88
                        self.assertLessEqual(res["simpleW"], max_simple, f"{ctx_msg}: #btnSimpleMode too wide ({res['simpleW']}px > {max_simple}px)")
                        self.assertEqual(res["blockedMoreItems"], [], f"{ctx_msg}: More popover items covered by another layer: {res['blockedMoreItems']}")

                    # 4. Library popout search: plugin names must get >= 48% of row width (never crushed by right-side metadata)
                    page.evaluate("""() => {
                        if (HX.layoutMode) HX.layoutMode.set('advanced');
                        if (HX.setView) HX.setView('arrange');
                        const app = document.getElementById('app');
                        if (app && app.classList.contains('browser-min') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
                        const inp = document.querySelector('#browser .br-search input');
                        if (inp) {
                            inp.value = 'Hypno';
                            inp.dispatchEvent(new Event('input', { bubbles: true }));
                        }
                    }""")
                    page.wait_for_timeout(200)
                    br_check = page.evaluate("""() => {
                        const pop = document.querySelector('.br-popout');
                        if (!pop || pop.hidden) return { ok: false, reason: 'popout not open', count: 0 };
                        const popW = pop.getBoundingClientRect().width;
                        const rows = Array.from(pop.querySelectorAll('.br-item:not(.folder)')).slice(0, 12);
                        const crushed = [];
                        for (const row of rows) {
                            const name = row.querySelector('.br-name');
                            if (!name) continue;
                            const nr = name.getBoundingClientRect();
                            if (nr.width < popW * 0.48) {
                                crushed.push({ name: name.textContent.trim(), w: Math.round(nr.width), popW: Math.round(popW) });
                            }
                        }
                        return { ok: rows.length > 0 && crushed.length === 0, count: rows.length, popW: Math.round(popW), crushed };
                    }""")
                    self.assertTrue(br_check["ok"], f"vp={vw}x{vh}: Library popout plugin names crushed by metadata: {br_check}")
                    ctx.close()
            finally:
                browser.close()

    def test_engine_panel_shows_its_state_and_keeps_the_tick_box_at_its_words(self) -> None:
        """The engine panel is higher than its frame: the state line used to be squeezed flat, and "Import: also copy
        audio" stood on the line under its box."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                got = page.evaluate("""() => {
                  const h = HX.h, pop = h('div.connect-pop', { style: { top: '40px', left: '10px' } },
                    h('pre.eng', null, 'Engine running\\nSong.ardour\\nhttp://127.0.0.1:50450/mcp'),
                    h('div', { style: { height: '600px' } }),
                    h('label.row.left', null, h('input', { type: 'checkbox' }), ' Import: also copy audio from outside the project'));
                  document.body.append(pop);
                  const box = pop.querySelector('input').getBoundingClientRect(), eng = pop.querySelector('.eng');
                  const r = document.createRange(); r.selectNodeContents(pop.querySelector('label').lastChild);
                  const words = r.getClientRects()[0];
                  return { eng: [eng.clientHeight, eng.scrollHeight], box: [box.top, box.bottom, box.right], words: [words.top, words.bottom, words.left] };
                }""")
            finally:
                browser.close()
        self.assertGreaterEqual(got["eng"][0], got["eng"][1] - 1, got)           # every line of the state is there
        self.assertLessEqual(got["words"][0], got["box"][1], got)                # box and first line stand side by side
        self.assertGreaterEqual(got["words"][1], got["box"][0], got)
        self.assertGreaterEqual(got["words"][2], got["box"][2] - 1, got)

    def test_review_intake_geometry_across_modes_and_widths(self) -> None:
        """The Review intake (Simple: two questions + one button; Advanced: the full intake + scan picker + taste list):
        no clipped text, no overlapping controls, every button reachable by a real hit-test, at both desktop widths."""
        import json as _json
        from playwright.sync_api import sync_playwright

        intake = {
            "answers": {"genre": "", "polish": "light", "pitch": "gentle", "timing": "gentle", "loudness": "streaming",
                        "vocal": "balanced", "brightness": "neutral", "scan_type": "quick_mix", "work_with_me": False,
                        "references": ["/x/a reference song.wav", "/x/another.flac"], "pitch_amount": None, "timing_amount": None, "lufs": None},
            "genre_guess": "pop ballad / singer-songwriter (vocal-led)", "genre_why": "72 BPM", "genres": ["Pop", "Rock", "House / Dance"],
            "taste": {"trained": True, "when": 1, "sources": ["a.als"], "skipped": [], "traits": [
                {"id": "a", "group": "Levels", "text": "Your harmonies sit about 3 dB below your lead vocal.", "kept": True},
                {"id": "b", "group": "Space", "text": "You pan keys and guitars wide.", "kept": False}]},
            "session": "Demo.ardour"}
        stub = ("() => { localStorage.setItem('hx.tourPrompted', '1'); HX.api.get = async (u) => { "
                "if (u.indexOf('/api/dawreview/intake') === 0) return " + _json.dumps(intake) + "; "
                "if (u.indexOf('/api/dawreview/state') === 0) return {connected: true, scanned: false, session: '/p/Demo.ardour'}; return {}; }; "
                "HX.api.post = async () => ({}); }")
        measure = """() => {
            document.querySelectorAll('.tour-nudge, .tour-offer, .toast').forEach(e => e.remove());
            const vis = el => { if (!el || el.hidden) return false; if (el.closest('details:not([open])') && el.tagName !== 'SUMMARY') return false;
                const cs = getComputedStyle(el); if (cs.display === 'none' || cs.visibility === 'hidden') return false;
                const r = el.getBoundingClientRect(); return r.width > 0 || r.height > 0; };
            const rv = document.querySelector('.rvi'); if (!rv) return { noPanel: true };
            const det = rv.querySelector('details'); if (det) det.open = true;
            const root = rv.closest('.rv-empty') || rv;
            const ctl = Array.from(root.querySelectorAll('button,select,input,summary')).filter(vis);
            const clipped = ctl.filter(b => b.tagName !== 'INPUT' && b.scrollWidth > b.clientWidth + 2).map(b => (b.id || b.className) + ':' + (b.textContent || '').trim().slice(0, 20));
            const rs = ctl.map(b => ({ n: (b.id || b.className || b.tagName) + ':' + (b.textContent || '').trim().slice(0, 14), r: b.getBoundingClientRect(), el: b }));
            const overlaps = [];
            for (let i = 0; i < rs.length; i++) for (let j = i + 1; j < rs.length; j++) {
                const a = rs[i], b = rs[j]; if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
                const ox = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left), oy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
                if (ox > 1 && oy > 1) overlaps.push([a.n, b.n, Math.round(ox), Math.round(oy)]);
            }
            const blocked = [];
            for (const b of ctl.filter(x => x.tagName === 'BUTTON' || x.tagName === 'SELECT')) {
                b.scrollIntoView({ block: 'center' }); const br = b.getBoundingClientRect();
                const hit = document.elementFromPoint(br.left + br.width / 2, br.top + br.height / 2);
                if (!hit || !(b === hit || b.contains(hit) || hit.contains(b))) blocked.push((b.id || b.className) + ' <- ' + (hit && (hit.id || hit.className)));
            }
            const svgs = Array.from(root.querySelectorAll('svg')).filter(vis).filter(s => { const q = s.getBoundingClientRect(); return q.width < 8 || q.height < 8; }).length;
            return { n: ctl.length, clipped, overlaps, blocked, svgs, wide: root.scrollWidth > root.clientWidth + 2 };
        }"""
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                for vw, vh in ((1440, 900), (1280, 800)):
                    ctx = browser.new_context(viewport={"width": vw, "height": vh})
                    page = ctx.new_page()
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && window.HX.realReview && window.HX.reviewIntake", timeout=15000)
                    page.evaluate(stub)
                    for mode in ("simple", "advanced"):
                        page.evaluate(f"() => {{ HX.layoutMode.set('{mode}'); HX.guidedReview.setLayout('advanced', {{ localOnly: true }}); HX.setView('review'); }}")
                        page.wait_for_timeout(300)
                        page.evaluate("() => { HX.realReview.reset(); HX.realReview.scan(false); }")
                        page.wait_for_selector(".rvi .rvi-opt", timeout=8000)
                        res = page.evaluate(measure)
                        msg = f"vp={vw}x{vh} mode={mode}"
                        self.assertFalse(res.get("noPanel"), f"{msg}: the intake did not show")
                        self.assertEqual(res["clipped"], [], f"{msg}: clipped text {res['clipped']}")
                        self.assertEqual(res["overlaps"], [], f"{msg}: overlapping controls {res['overlaps']}")
                        self.assertEqual(res["blocked"], [], f"{msg}: controls covered by another layer {res['blocked']}")
                        self.assertEqual(res["svgs"], 0, f"{msg}: collapsed SVGs")
                        self.assertFalse(res["wide"], f"{msg}: the intake scrolls sideways")
                        if mode == "simple":
                            self.assertLessEqual(res["n"], 8, f"{msg}: Simple shows at most two questions, one big button and the taste link")
                    ctx.close()
            finally:
                browser.close()

    def _small_window_page(self, p):
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True)
        page = browser.new_context(viewport={"width": 1024, "height": 720}).new_page()
        page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
        page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
        page.wait_for_function("() => window.HX && HX.exportDialog && HX.ampModeler && HX.guardedPost", timeout=15000)
        return browser, page

    def test_export_footer_and_amp_status_in_small_windows(self) -> None:
        """No row of the Export window shows beneath its footer, a field reached by Tab stops above it, and the
        status line of the Amp & Tone Studio is in view without scrolling."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._small_window_page(p)
            try:
                for vw, vh in ((1024, 720), (1280, 800)):
                    page.set_viewport_size({"width": vw, "height": vh})
                    page.evaluate("() => { HX.exportDialog.open(); }")
                    page.wait_for_selector(".export-dlg .exp-actions", timeout=5000)
                    page.wait_for_timeout(300)
                    got = page.evaluate("""() => {
                        const d = document.querySelector('.export-dlg'), f = d.querySelector('.exp-actions');
                        d.scrollTop = 0;
                        const box = d.getBoundingClientRect(), foot = f.getBoundingClientRect();
                        const under = [];
                        for (let y = foot.top + 2; y < box.bottom - 2; y += 4) {
                            const el = document.elementFromPoint(foot.left + foot.width / 2, y);
                            if (el && d.contains(el) && !f.contains(el)) under.push(el.id || el.className || el.tagName);
                        }
                        d.querySelector('#expName').focus();
                        const name = d.querySelector('#expName').getBoundingClientRect();
                        return { scrolls: d.scrollHeight > d.clientHeight, gap: box.bottom - foot.bottom, under,
                                 name: name.bottom, foot: f.getBoundingClientRect().top };
                    }""")
                    if (vw, vh) == (1024, 720):
                        self.assertTrue(got["scrolls"], got)   # else this proves nothing
                    self.assertLessEqual(got["gap"], 2, got)
                    self.assertEqual(got["under"], [], got)
                    self.assertLessEqual(got["name"], got["foot"], got)
                    page.keyboard.press("Escape")
                    page.wait_for_selector(".export-dlg", state="hidden", timeout=5000)

                    page.evaluate("() => { HX.ampModeler.open(); }")
                    page.wait_for_selector(".hx-amp-status", timeout=5000)
                    page.wait_for_timeout(300)
                    amp = page.evaluate("""() => {
                        const b = document.querySelector('.hx-amp-body'), s = document.querySelector('.hx-amp-status').getBoundingClientRect();
                        const el = document.elementFromPoint(s.left + s.width / 2, s.top + s.height / 2);
                        return { scrolls: b.scrollHeight > b.clientHeight, top: s.top, bottom: s.bottom, h: innerHeight,
                                 seen: !!(el && el.closest('.hx-amp-status')) };
                    }""")
                    self.assertTrue(amp["scrolls"], amp)
                    self.assertLessEqual(amp["bottom"], amp["h"], amp)
                    self.assertTrue(amp["seen"], amp)
                    page.evaluate("() => { HX.ampModeler.close(); }")
            finally:
                browser.close()

    def test_a_song_with_files_on_another_computer_is_opened_only_after_a_yes(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._small_window_page(p)
            try:
                page.evaluate("""() => {
                    window._sent = [];
                    HX.askUnsaved = async () => ({});
                    HX.api.post = async (url, body) => {
                        window._sent.push(body);
                        if (body.known_computers) return { ok: true };
                        throw Object.assign(new Error('other'), { status: 409, body: { error: 'other', other_computers: ['studio-pc'] } });
                    };
                }""")
                for button, sent, result in (("Cancel", 1, None), ("Open the song", 2, {"ok": True})):
                    page.evaluate("() => { window._sent.length = 0; window._got = 'waiting'; HX.guardedPost('/api/daw/open', { path: 'a' }, 'x').then(r => { window._got = r; }); }")
                    box = page.get_by_text("Open files on another computer?")
                    box.wait_for(timeout=5000)
                    self.assertTrue(page.get_by_text("This song uses files on: studio-pc.").is_visible())
                    page.get_by_role("button", name=button, exact=True).click()
                    page.wait_for_function("() => window._got !== 'waiting'", timeout=5000)
                    self.assertEqual(page.evaluate("() => window._got"), result)
                    self.assertEqual(page.evaluate("() => window._sent.length"), sent)
                self.assertEqual(page.evaluate("() => window._sent[1]"), {"path": "a", "known_computers": ["studio-pc"]})
                # Cancel takes "Opening…" back from the engine button
                page.evaluate("() => { HX.api.inApp = true; window._done = false; HX.menuSession({ op: 'open', path: '/x/Song.ardour' }).then(() => { window._done = true; }); }")
                page.get_by_text("Open files on another computer?").wait_for(timeout=5000)
                self.assertEqual(page.evaluate("() => document.querySelector('#connectLabel').textContent"), "Opening…")
                page.get_by_role("button", name="Cancel", exact=True).click()
                page.wait_for_function("() => window._done", timeout=5000)
                self.assertNotEqual(page.evaluate("() => document.querySelector('#connectLabel').textContent"), "Opening…")
            finally:
                browser.close()

    def test_native_daw_modern_ui_and_light_theme_invariants(self):
        """Real-browser CI regression gate for Native HypnoDAW (Dark & Light, 1440x900 & 1280x800)."""
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
                page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                page.wait_for_function("() => window.HX && HX.emulator", timeout=15000)
                page.evaluate("() => { HX.emulator.set('default', { silent: true }); if (HX.layoutMode) HX.layoutMode.set('advanced'); }")
                page.wait_for_timeout(120)

                # 1. Assistant must use clean sans-serif, never serif
                as_font = page.evaluate("""() => {
                    const el = document.querySelector('#assistant .msg.ai, #assistant .as-head .t');
                    return el ? getComputedStyle(el).fontFamily.toLowerCase() : '';
                }""")
                self.assertNotIn("georgia", as_font, f"Assistant must use sans-serif, got: {as_font}")
                self.assertNotIn("iowan", as_font, f"Assistant must use sans-serif, got: {as_font}")

                # 2. Native Browser must put Categories above Collections
                br_order = page.evaluate("""() => {
                    const labels = Array.from(document.querySelectorAll('#browser .br-group.label')).map(e => e.textContent.trim().toLowerCase());
                    return { labels, catIdx: labels.indexOf('categories'), colIdx: labels.indexOf('collections') };
                }""")
                self.assertTrue(br_order["catIdx"] >= 0 and (br_order["colIdx"] < 0 or br_order["catIdx"] < br_order["colIdx"]), f"Categories must come before Collections in native DAW: {br_order}")

                # 3. Mixer & Session Track Width readouts must use % (never raw px)
                for view in ("mixer", "session"):
                    page.evaluate(f"() => {{ HX.setView('{view}'); }}")
                    page.wait_for_timeout(100)
                    wtxt = page.evaluate("() => (document.querySelector('#view' + ('" + view + "'[0].toUpperCase() + '" + view + "'.slice(1)) + ' .hx-width-val')?.textContent || '').trim()")
                    if wtxt:
                        self.assertIn("%", wtxt, f"Native {view} Track Width must use %, got: {wtxt}")
                        self.assertNotIn("px", wtxt.lower(), f"Native {view} Track Width must not expose px: {wtxt}")

                # 4. Light-theme meter background (--m-bg) must be a light surface (luminance > 180), never dark navy/black
                page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                page.wait_for_timeout(80)
                mbg = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--m-bg').trim()")
                self.assertTrue(mbg.startswith("#") and len(mbg) == 7, f"Expected hex --m-bg in light theme, got: {mbg}")
                r, g, b = int(mbg[1:3], 16), int(mbg[3:5], 16), int(mbg[5:7], 16)
                self.assertGreater((r + g + b) / 3, 180, f"Light theme --m-bg must be light studio silver, not dark block: {mbg}")

                ctx.close()
            finally:
                browser.close()


    # ------------------------------------------------------------------ helpers for the ratchet tests
    @staticmethod
    def _settle(page, cond_js, arg=None, timeout=8000):
        """Wait until cond_js is true (a slow, busy CI runner paints later than a desktop), then let the assertion judge."""
        try:
            page.wait_for_function(cond_js, arg=arg, timeout=timeout)
        except Exception:
            pass

    def _open_page(self, p, width=1440, height=900):
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": width, "height": height})
        page = ctx.new_page()
        page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
        page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
        page.wait_for_function("() => window.HX && HX.emulator", timeout=15000)
        page.evaluate("() => { document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove()); if (HX.layoutMode) HX.layoutMode.set('advanced'); }")
        return browser, page

    @staticmethod
    def _set_theme(page, theme):
        page.evaluate(
            "(t) => { if (t === 'light') document.documentElement.dataset.theme = 'light'; else delete document.documentElement.dataset.theme; if (HX.emit) HX.emit('theme'); }",
            theme,
        )
        page.wait_for_timeout(250)

    # JS hook: record arrangement-canvas text (with the pixel underneath it) and the 5x5 fade-handle outlines.
    _ARR_CANVAS_HOOK = """() => {
        window.__arrText = []; window.__arrHandles = [];
        const P = CanvasRenderingContext2D.prototype;
        if (!P.__hxOrig) P.__hxOrig = { fillText: P.fillText, strokeRect: P.strokeRect };
        const onLanes = (ctx) => ctx.canvas && ctx.canvas.parentElement && ctx.canvas.parentElement.classList.contains('arr-lanes');
        P.fillText = function (t, x, y) {
            try {
                if (onLanes(this)) {
                    const tr = this.getTransform();
                    const d = this.getImageData(Math.round(tr.a * (x + 4) + tr.e), Math.round(tr.d * y + tr.f), 1, 1).data;
                    window.__arrText.push({ t: String(t), fs: String(this.fillStyle), ga: this.globalAlpha, bg: [d[0], d[1], d[2]], font: this.font,
                                            px: Math.round(tr.a * (x + 4) + tr.e), py: Math.round(tr.d * y + tr.f), cw: this.canvas.width, ch: this.canvas.height });
                }
            } catch (e) {}
            return P.__hxOrig.fillText.apply(this, arguments);
        };
        P.strokeRect = function (x, y, w, h) {
            try { if (onLanes(this) && w === 5 && h === 5) window.__arrHandles.push([x, y]); } catch (e) {}
            return P.__hxOrig.strokeRect.apply(this, arguments);
        };
    }"""

    # ------------------------------------------------------------------ 1. light-mode flat meter wells
    def test_light_mode_meter_wells_are_flat_and_light(self) -> None:
        from playwright.sync_api import sync_playwright

        lum_js = """(css) => {
            const m = (css || '').match(/[\\d.]+/g) || [];
            const lin = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
            return 0.2126 * lin(+m[0]) + 0.7152 * lin(+m[1]) + 0.0722 * lin(+m[2]);
        }"""
        with sync_playwright() as p:
            browser, page = self._open_page(p)
            try:
                page.evaluate("() => HX.setView('mixer')")
                page.wait_for_timeout(300)

                # Dark default: sanity-check that the wells are dark so the light assertions below prove a real switch.
                dark = page.evaluate("() => [...document.querySelectorAll('.hx-crt-bezel')].map(e => getComputedStyle(e).backgroundColor)")
                self.assertTrue(dark, "expected .hx-crt-bezel elements in the DOM")
                for bg in dark:
                    self.assertLess(page.evaluate(f"(c) => ({lum_js})(c)", bg), 0.25, f"dark theme CRT bezel should stay dark: {bg}")

                self._set_theme(page, "light")
                page.evaluate("() => HX.setView('mixer')")
                page.wait_for_timeout(300)

                bez = page.evaluate("""() => [...document.querySelectorAll('.hx-crt-bezel')].map(e => {
                    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
                    const glass = e.querySelector('.hx-crt-glass');
                    const gcs = glass ? getComputedStyle(glass) : null;
                    return { bg: cs.backgroundColor, vis: r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden',
                             glassImg: gcs ? gcs.backgroundImage : 'none', glassBg: gcs ? gcs.backgroundColor : 'rgba(0, 0, 0, 0)' };
                })""")
                self.assertTrue(bez, "expected .hx-crt-bezel elements in the DOM")
                # Some wells live in panels that are collapsed in the mixer view (0x0); the flat-light rule must hold for every
                # well in the DOM, visible or not, so the first time one is shown it is already light.
                for b in bez:
                    lum = page.evaluate(f"(c) => ({lum_js})(c)", b["bg"])
                    self.assertGreater(lum, 0.5, f"light-theme .hx-crt-bezel must be a flat light well, got {b['bg']} (L={lum:.3f}, visible={b['vis']})")
                    self.assertEqual(b["glassImg"], "none", f"light-theme .hx-crt-glass must have no vignette/gradient: {b}")
                    self.assertLess(float((b["glassBg"].split(",")[3].strip(" )") if b["glassBg"].count(",") == 3 else 1)), 0.01, f"light-theme .hx-crt-glass must be transparent: {b}")

                # Mixer strip meter canvases (drawn by crt_meters.js): centre pixel must be a light surface.
                self._settle(page, """() => [...document.querySelectorAll('.strip canvas.meter')].some((c) => {
                    const r = c.getBoundingClientRect();
                    if (r.width < 4 || r.height < 4 || !c.width || !c.height) return false;
                    return c.getContext('2d').getImageData(c.width >> 1, c.height >> 1, 1, 1).data[3] > 0; })""")
                px = page.evaluate("""() => {
                    const out = [];
                    for (const c of document.querySelectorAll('.strip canvas.meter')) {
                        const r = c.getBoundingClientRect();
                        if (r.width < 4 || r.height < 4 || !c.width || !c.height) continue;
                        const d = c.getContext('2d').getImageData(c.width >> 1, c.height >> 1, 1, 1).data;
                        out.push([d[0], d[1], d[2], d[3]]);
                    }
                    return out;
                }""")
                self.assertTrue(px, "expected visible strip meter canvases in the mixer view")
                for rgba in px:
                    self.assertTrue(all(ch > 180 for ch in rgba[:3]), f"light-theme meter canvas centre pixel must be light, got {rgba}")
            finally:
                browser.close()

    # ------------------------------------------------------------------ 2. WCAG clip-title readability
    def test_arrangement_clip_titles_meet_wcag_contrast_in_dark_and_light(self) -> None:
        """Every clip title drawn on the arrangement canvas must reach WCAG AA (4.5:1, or 3:1 for large text).

        Clip titles are painted with ctx.fillText on the lanes canvas (no DOM node), so the hook records each title's
        fillStyle and the real pixel underneath it just before it is painted.
        """
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_page(p)
            try:
                page.evaluate("() => HX.setView('arrange')")
                page.evaluate(self._ARR_CANVAS_HOOK)
                names = page.evaluate("() => { const n = new Set(); HX.S.session.tracks.forEach(t => (t.clips || []).forEach(c => c.name && n.add(c.name))); return [...n]; }")
                if not names:
                    self.skipTest("default demo project has no clips to measure")
                offenders = []
                for theme in ("dark", "light"):
                    self._set_theme(page, theme)
                    # Measure a second, settled redraw. On a busy CI runner the first paint after the page opens came
                    # while the window was still settling its height, and rows past the canvas edge had their titles
                    # drawn into nothing (the hook read a blank pixel, rgb 0,0,0). The app no longer draws those rows
                    # (test_arrangement_draws_no_clip_titles_past_the_canvas_edge) and titles cut by the edge are
                    # skipped below. A title that is really too faint reads the same on every redraw.
                    for _ in range(2):
                        page.evaluate("() => { HX.setView('arrange'); window.__arrText = []; HX.arrange.dirty = true; }")
                        page.wait_for_timeout(350)
                        self._settle(page, "(names) => (window.__arrText || []).some((r) => names.some((n) => r.t.startsWith(n)))", names)
                    rows = page.evaluate("""(names) => {
                        const lin = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
                        const L = (r, g, b) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
                        const cv = document.createElement('canvas').getContext('2d');
                        const out = [];
                        for (const rec of window.__arrText) {
                            if (!names.some((n) => rec.t.startsWith(n))) continue;
                            // a title on a row cut by the canvas edge has no pixel under its middle: nobody sees it
                            if (rec.px < 0 || rec.py < 0 || rec.px >= rec.cw || rec.py >= rec.ch) continue;
                            cv.fillStyle = '#000'; cv.fillStyle = rec.fs;          // normalise hex/rgba/named colours
                            const norm = cv.fillStyle;
                            let r, g, b, a = 1;
                            if (norm[0] === '#') { r = parseInt(norm.slice(1, 3), 16); g = parseInt(norm.slice(3, 5), 16); b = parseInt(norm.slice(5, 7), 16); }
                            else { const m = norm.match(/[\\d.]+/g).map(Number); [r, g, b] = m; if (m.length > 3) a = m[3]; }
                            a *= rec.ga;
                            const bg = rec.bg;
                            const fr = r * a + bg[0] * (1 - a), fg = g * a + bg[1] * (1 - a), fb = b * a + bg[2] * (1 - a);
                            const l1 = L(fr, fg, fb), l2 = L(bg[0], bg[1], bg[2]);
                            const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
                            const px = parseFloat((rec.font.match(/([\\d.]+)px/) || [0, 12])[1]);
                            const bold = /^(bold|[6-9]00)\\b/.test(rec.font.trim());
                            const large = px >= 18.66 || (bold && px >= 14);
                            out.push({ title: rec.t, ink: norm, a, bg, ratio, need: large ? 3 : 4.5, px });
                        }
                        return out;
                    }""", names)
                    self.assertTrue(rows, f"no clip titles were painted in the {theme} theme")
                    for r in rows:
                        if r["ratio"] < r["need"]:
                            offenders.append(f"{theme}: '{r['title']}' ink {r['ink']} (a={r['a']:.2f}) on rgb{tuple(r['bg'])} = {r['ratio']:.2f}:1 < {r['need']}:1 at {r['px']}px")
                uniq = sorted(set(offenders))
                self.assertFalse(
                    uniq,
                    "APP BUG: clip titles below WCAG AA (%d distinct, showing 8):\n  %s" % (len(uniq), "\n  ".join(uniq[:8])),
                )
            finally:
                browser.close()

    # ------------------------------------------------------------------ 2b. no clip titles drawn past the canvas
    def test_arrangement_draws_no_clip_titles_past_the_canvas_edge(self) -> None:
        """Rows below the lanes canvas must not be drawn at all.

        The lanes canvas covers the visible rows plus a little; rows past it have no pixels to land on. A 40 px
        culling margin used to draw their clip titles into nothing, and on the macOS CI runner the first paint
        (window still settling its height) put titles there, so the contrast check read a blank pixel (rgb 0,0,0).
        A row that straddles the bottom edge is drawn (its title may sit up to half a header past the edge).
        """
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_page(p, 1280, 800)
            try:
                page.evaluate("() => HX.setView('arrange')")
                page.evaluate(self._ARR_CANVAS_HOOK)
                names = page.evaluate("() => { const n = new Set(); HX.S.session.tracks.forEach(t => (t.clips || []).forEach(c => c.name && n.add(c.name))); return [...n]; }")
                if not names:
                    self.skipTest("default demo project has no clips to measure")
                offenders = []
                seen = 0
                for h in range(560, 781, 20):
                    page.set_viewport_size({"width": 1280, "height": h})
                    page.wait_for_timeout(120)
                    page.evaluate("() => { window.__arrText = []; HX.arrange.dirty = true; }")
                    page.wait_for_timeout(250)
                    self._settle(page, "(names) => (window.__arrText || []).some((r) => names.some((n) => r.t.startsWith(n)))", names)
                    for r in page.evaluate("() => window.__arrText || []"):
                        if not any(r["t"].startswith(n) for n in names):
                            continue
                        seen += 1
                        past = r["py"] - r["ch"]
                        if r["py"] < -12 or past > 12:
                            offenders.append(f"{h}px window: '{r['t']}' drawn at y={r['py']} on a {r['ch']} px canvas")
                self.assertGreater(seen, 0, "no clip titles were painted")
                self.assertFalse(offenders, "clip titles drawn where the lanes canvas has no pixels:\n  " + "\n  ".join(sorted(set(offenders))[:8]))
            finally:
                browser.close()

    # ------------------------------------------------------------------ 2c. the song name in a squeezed top bar
    def test_top_bar_song_name_is_readable_or_hidden_never_a_sliver(self) -> None:
        """At 80% UI zoom the top bar shows the HypnoMix logo and the open song's name. In a 1280x800 window the brand
        box is squeezed to the logo, and the name used to be cut to a bare "/ |". Now it shows a few letters with an
        ellipsis, or moves out of sight and leaves the logo alone; and when even the logo leaves no room for the group's
        More button (which it cut by 12 px), the logo steps aside too."""
        from playwright.sync_api import sync_playwright

        js = """() => {
            const s = document.getElementById('sessionName'), b = document.querySelector('#app .topbar .topbar-left > .brand');
            const L = document.querySelector('#app .topbar .topbar-left');
            const over = L ? L.scrollWidth - L.clientWidth : 0;
            if (!s || !b || getComputedStyle(b).display === 'none') return { shown: 0, text: '', brand: false, over };
            const r = s.getBoundingClientRect(), br = b.getBoundingClientRect();
            const w = Math.max(0, Math.min(r.right, br.right) - Math.max(r.left, br.left));
            const h = Math.max(0, Math.min(r.bottom, br.bottom) - Math.max(r.top, br.top));
            return { shown: w > 0 && h > 4 ? w : 0, text: s.textContent, brand: true, over };
        }"""
        with sync_playwright() as p:
            for (w, h), must_show in (((1280, 800), False), ((1440, 900), True)):
                browser, page = self._open_page(p, w, h)
                try:
                    page.evaluate("() => { HX.setUiZoomPct(80); HX.setView('arrange'); }")
                    page.wait_for_timeout(400)
                    got = page.evaluate(js)
                    # the top bar's left group never cuts its own More button: in a tight window the logo steps aside
                    self.assertLessEqual(got["over"], 1, f"{w}x{h} at 80%: the top bar's left group overflows by {got['over']} px")
                    if must_show:
                        self.assertTrue(got["brand"], "the brand box should show at 80% UI zoom in a 1440x900 window")
                    shown = got["shown"]
                    self.assertTrue(shown == 0 or shown >= 36,
                                    f"{w}x{h} at 80%: only {shown:.0f} px of the song name '{got['text']}' shows: a sliver like '/ |'")
                    if must_show:
                        self.assertGreaterEqual(shown, 36, f"{w}x{h} at 80%: the song name should show, got {shown:.0f} px")
                finally:
                    browser.close()

    def test_session_with_no_tracks_stacks_scenes_and_says_how_to_add_a_track(self) -> None:
        """With every track deleted the Session grid used the column rule "repeat(0, ...) 176px", which is not valid CSS:
        the browser dropped it and the scene names fell into one row of cut-off labels ("8 bar", "16 ba"). Now the scene
        column keeps its width, the scenes stack, and a line says how to add a track, as the Arrangement does."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_page(p)
            try:
                page.evaluate("""() => {
                    HX.S.session.tracks = HX.S.session.tracks.filter(t => t.isReturn || t.isMaster);
                    HX.S.ui.trackId = null; HX.emit('session'); HX.emit('tracks'); HX.setView('session');
                }""")
                page.wait_for_timeout(600)
                got = page.evaluate("""() => {
                    const g = document.querySelector('.sg-grid'), hint = document.querySelector('.sg-empty');
                    const cols = g ? getComputedStyle(g).gridTemplateColumns.split(' ').filter(Boolean) : [];
                    const r = hint && !hint.hidden ? hint.getBoundingClientRect() : null;
                    return { cols, hint: r ? { h: r.height, text: hint.textContent } : null };
                }""")
                self.assertEqual(len(got["cols"]), 1, f"the empty Session grid should have just the scene column, got {got['cols']}")
                self.assertGreaterEqual(float(got["cols"][0].rstrip("px")), 100, f"scene column too narrow: {got['cols']}")
                self.assertIsNotNone(got["hint"], "an empty Session should say how to add a track")
                self.assertGreater(got["hint"]["h"], 10)
                self.assertIn("+ Audio track", got["hint"]["text"])
                page.click(".sg-empty .hx-empty-add")
                page.wait_for_timeout(400)
                gone = page.evaluate("() => { const h = document.querySelector('.sg-empty'); return !h || h.hidden; }")
                self.assertTrue(gone, "the hint should go away once a track exists")
            finally:
                browser.close()

    def test_mixer_with_no_tracks_offers_a_track_and_fit_keeps_strips_narrow(self) -> None:
        """An empty session's Mixer showed only the two returns, which Fit stretched to about 500 px each, and nothing
        said how to add a track (the bar's + Track sits under More). Now Fit stops at 220 px a strip, and a hint with
        a + Audio track button sits where the track strips would be."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_page(p)
            try:
                page.evaluate("""() => {
                    HX.S.session.tracks = HX.S.session.tracks.filter(t => t.isReturn || t.isMaster);
                    HX.S.ui.trackId = null; HX.emit('session'); HX.emit('tracks'); HX.setView('mixer');
                }""")
                page.wait_for_timeout(500)
                page.evaluate("() => HX.fitMixer && HX.fitMixer()")
                page.wait_for_timeout(400)
                got = page.evaluate("""() => {
                    const widths = [...document.querySelectorAll('.view-mixer .strip:not(.master)')]
                        .map(s => s.getBoundingClientRect().width).filter(w => w > 0);
                    const b = document.querySelector('.view-mixer .mx-empty .hx-empty-add');
                    const r = b ? b.getBoundingClientRect() : null;
                    return { widths, btn: r && r.width > 0 ? [r.width, r.height] : null };
                }""")
                self.assertTrue(got["widths"], "the returns should still show")
                self.assertLessEqual(max(got["widths"]), 221, f"Fit stretched the strips: {got['widths']}")
                self.assertIsNotNone(got["btn"], "an empty Mixer should offer a + Audio track button")
                self.assertGreaterEqual(min(got["btn"]), 16)
                page.click(".view-mixer .mx-empty .hx-empty-add")
                page.wait_for_timeout(500)
                after = page.evaluate("() => [HX.S.session.tracks.length, !!document.querySelector('.view-mixer .mx-empty')]")
                self.assertEqual(after, [1, False], "the button adds a track and the hint goes away")
            finally:
                browser.close()

    # Every visible text node checked against WCAG AA (4.5:1, or 3:1 for large text) on its real background: colours are
    # resolved through a 1x1 canvas, so color(srgb ...) and color-mix() backgrounds read right. Disabled controls are exempt,
    # and so are the meter scale numbers (left for later). `only` limits the check to a selector.
    _AA_AUDIT = r"""
        (only) => {
          // measure what stays on screen: menus and dialogs fade in (hxPopIn / hxModalIn, 140 ms), and on a busy runner
          // the first menus were still near opacity 0 when measured (every item read 1:1). Infinite pulses can't finish.
          document.getAnimations().forEach((a) => { try { a.finish(); } catch (_) {} });
          const cv = document.createElement('canvas'); cv.width = cv.height = 1; const cx = cv.getContext('2d', { willReadFrequently: true });
          const rgba = (c) => { cx.clearRect(0,0,1,1); cx.fillStyle = '#000'; cx.fillStyle = c; cx.fillRect(0,0,1,1); const d = cx.getImageData(0,0,1,1).data; return [d[0], d[1], d[2], d[3] / 255]; };
          const lum = ([r,g,b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126*f(r) + 0.7152*f(g) + 0.0722*f(b); };
          const blend = (top, bot) => { const a = top[3]; return [top[0]*a + bot[0]*(1-a), top[1]*a + bot[1]*(1-a), top[2]*a + bot[2]*(1-a), 1]; };
          const bgOf = (el) => { const stack = []; let e = el; while (e && e.nodeType === 1) { const cs = getComputedStyle(e); if (cs.backgroundImage && cs.backgroundImage !== 'none') return null; const c = rgba(cs.backgroundColor); if (c[3] > 0) { stack.push(c); if (c[3] >= 0.99) break; } e = e.parentElement; } let out = [255,255,255,1]; if (!stack.length || stack[stack.length-1][3] < 0.99) out = document.documentElement.dataset.theme === 'light' ? [255,255,255,1] : [0,0,0,1]; for (let i = stack.length - 1; i >= 0; i--) out = blend(stack[i], out); return out; };
          const out = []; const seen = new Set();
          const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
          let n; while ((n = walker.nextNode())) {
            const t = n.textContent.trim(); if (t.length < 2) continue;
            const el = n.parentElement; if (!el || seen.has(el)) continue; seen.add(el);
            const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) continue;
            const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) continue;
            if (el.closest('[disabled], [aria-disabled="true"], .disabled, .is-disabled, [hidden], canvas, svg')) continue;
            if (only && !el.closest(only)) continue;
            if (el.closest('.fader-wrap .scale')) continue;
            const hit = document.elementFromPoint(Math.min(innerWidth-1, Math.max(0, r.left + Math.min(r.width/2, 8))), Math.min(innerHeight-1, Math.max(0, r.top + r.height/2)));
            if (!hit || !(hit === el || el.contains(hit) || hit.contains(el))) continue;
            let op = 1; for (let e = el; e && e.nodeType === 1; e = e.parentElement) op *= parseFloat(getComputedStyle(e).opacity);
            const bg = bgOf(el); if (!bg) continue;
            let fg = rgba(cs.color); fg = blend([fg[0], fg[1], fg[2], fg[3] * op], bg);
            const L1 = lum(fg), L2 = lum(bg); const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
            const px = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight) >= 700; const large = px >= 24 || (bold && px >= 18.66);
            const need = large ? 3 : 4.5;
            if (ratio < need) out.push({ ratio: Math.round(ratio*100)/100, px: Math.round(px*10)/10, t: t.slice(0, 28), sel: el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + '.' + String(el.className).split(' ').slice(0,2).join('.'), x: Math.round(r.x), y: Math.round(r.y) });
          }
          out.sort((a, b) => a.ratio - b.ratio); return out;
        }
    """

    def test_text_meets_wcag_aa_in_every_theme_and_main_view(self) -> None:
        """Found by a contrast sweep of 12 themes x 4 views: Session clip names on darker clip colours (dark, 3.3:1), the
        Review "key" badge and "Connect AI Key" link (light, 1.7 and 2.2:1), the lit Follow button (Session Classic, 1.25:1),
        the lit Library and Devices toggles (Slate, Forest, Analog, Paper, Rainbow, 3.1-4.1:1), counts on selected rows and
        the Session knob names (Analog, Forest, Crimson, 3.4-4.4:1)."""
        from playwright.sync_api import sync_playwright

        themes = ["dark", "light", "session-classic", "midnight", "slate", "forest", "crimson", "analog", "psychedelic", "rainbow", "paper"]
        bad = []
        with sync_playwright() as p:
            browser, page = self._open_page(p)
            try:
                for theme in themes + ["session-mid-dark"]:
                    page.evaluate("(t) => { document.documentElement.dataset.theme = t; HX.emit('theme'); }", theme)
                    # Session Mid-Dark is mid-grey by design: its dimmest text tier cannot reach 4.5:1 there, so only the
                    # two items that read worst (2.5:1) are held to it
                    only = "#btnFollow, .rv-listener-key-warn" if theme == "session-mid-dark" else None
                    for view in ("arrange", "mixer", "session", "review", "review-advanced"):
                        page.evaluate("(v) => { HX.guidedReview.setLayout(v === 'review-advanced' ? 'advanced' : 'guided', { localOnly: true }); HX.setView(v.split('-')[0]); }", view)
                        page.wait_for_timeout(350)
                        for r in page.evaluate(self._AA_AUDIT, only):
                            bad.append(f"{theme}/{view}: {r['ratio']}:1 {r['px']}px {r['sel']} '{r['t']}'")
            finally:
                browser.close()
        self.assertEqual(bad, [], "text below WCAG AA:\n" + "\n".join(bad[:40]))

    def test_menu_text_and_shortcuts_meet_wcag_aa(self) -> None:
        """The top menus' shortcut hints (⌘T, ⇧⌘R...) were faded to 0.76 on top of the second text tier: 4.1:1 in dark."""
        from playwright.sync_api import sync_playwright

        openers = {
            "create": "() => { document.getElementById('btnCreateMenu').click(); }",
            "file": "() => { [...document.querySelectorAll('button')].find(x => /^File/.test(x.textContent.trim()) && x.offsetParent && x.getBoundingClientRect().top < 30).click(); }",
            "help": "() => { [...document.querySelectorAll('button')].find(x => /^Help/.test(x.textContent.trim()) && x.offsetParent && x.getBoundingClientRect().top < 30).click(); }",
        }
        bad = []
        with sync_playwright() as p:
            browser, page = self._open_page(p)
            try:
                for theme in ("dark", "light"):
                    self._set_theme(page, theme)
                    for name, js in openers.items():
                        page.keyboard.press("Escape")
                        page.mouse.click(720, 840)
                        page.evaluate(js)
                        page.wait_for_timeout(300)
                        shown = page.evaluate("() => [...document.querySelectorAll('.top-pop')].some(e => !e.hidden && getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().height > 20)")
                        self.assertTrue(shown, f"the {name} menu should open")
                        for r in page.evaluate(self._AA_AUDIT, ".top-pop"):
                            bad.append(f"{theme}/{name}: {r['ratio']}:1 {r['px']}px {r['sel']} '{r['t']}'")
            finally:
                browser.close()
        self.assertEqual(bad, [], "menu text below WCAG AA:\n" + "\n".join(bad[:30]))

    def test_first_load_does_not_jump_as_the_simple_layout_settles(self) -> None:
        """A new user's first look: the page painted with the Library, the Devices panel and the Assistant at the side, then
        Simple layout folded them about a second later and everything jumped (a cumulative layout shift of 0.5). Now the
        layout is set before the first paint (shift under 0.05), and an Assistant kept at the side still ends up there."""
        from playwright.sync_api import sync_playwright

        # The app serves every <script src="js/..."> as one js/bundle.js at the FIRST such tag: one placed early (as the
        # first try of this fix did, right after <div id="app">) runs the whole app before the page body exists.
        page_html = INDEX_HTML.read_text(encoding="utf-8")
        first_js = re.search(r'<script\s+src="(js/[^"]+)"\s*></script>', page_html)   # daw.py's _JS_SCRIPT_RE
        self.assertLess(page_html.index('id="noEngine"'), first_js.start(),
                        "a <script src=\"js/...\"> before the page body would carry the whole bundle there")

        hook = """(() => { window.__ls = 0; try { new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__ls += e.value; })
            .observe({ type: 'layout-shift', buffered: true }); } catch (e) {}
            try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {} })()"""
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                for (w, h), prefs in (((1440, 900), {}), ((1280, 800), {}), ((1440, 900), {"hx.pref.asBottomDock": "false"})):
                    page = browser.new_context(viewport={"width": w, "height": h}).new_page()
                    page.add_init_script(hook)
                    if prefs:
                        page.add_init_script("(p) => { for (const k in p) localStorage.setItem(k, p[k]); }".replace("(p) =>", "((p) =>") + ")(" + json.dumps(prefs) + ")")
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && HX.emulator", timeout=15000)
                    page.wait_for_timeout(2000)
                    cls = page.evaluate("() => window.__ls")
                    end = page.evaluate("""() => { const a = document.getElementById('app'), sc = document.querySelector('.sidecol');
                        return { pending: a.classList.contains('as-dock-pending'), docked: a.classList.contains('as-bottom-dock'),
                                 side: sc ? sc.getBoundingClientRect().width : 0 }; }""")
                    self.assertFalse(end["pending"], "the first-paint stand-in should be gone once the page has settled")
                    if prefs:
                        self.assertFalse(end["docked"])
                        self.assertGreater(end["side"], 100, "an Assistant kept at the side should still be there")
                    else:
                        self.assertLess(cls, 0.05, f"{w}x{h}: the first load shifted the layout by {cls:.3f}")
                        self.assertTrue(end["docked"])
                        self.assertEqual(end["side"], 0)
                    page.context.close()
            finally:
                browser.close()

    def test_first_paint_stand_in_lifts_even_if_the_app_scripts_fail(self) -> None:
        """review R9: as-dock-pending was lifted only by js/layout_mode.js init(), so a script error before it left the
        side column hidden for good. The head script now lifts it itself 2 s after the page has loaded."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
                page.route("**/js/**", lambda route: route.abort())          # no app script runs at all
                page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                self.assertTrue(page.evaluate("() => document.getElementById('app').classList.contains('as-dock-pending')"),
                                "the stand-in is set before the first paint")
                page.wait_for_function("() => !document.getElementById('app').classList.contains('as-dock-pending')",
                                       timeout=6000)
                page.context.close()
            finally:
                browser.close()

    # ------------------------------------------------------------------ 3. no fade-handle clutter at rest
    def test_fade_handles_hidden_at_rest_and_shown_on_hover(self) -> None:
        """Fade handles are painted (6x6 squares, 5x5 outline) on the arrangement canvas only for the selected or hovered clip."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_page(p)
            try:
                page.evaluate("() => { HX.setView('arrange'); if (HX.clearClipSelection) HX.clearClipSelection(); HX.S.ui.clipId = null; }")
                page.evaluate(self._ARR_CANVAS_HOOK)
                page.mouse.move(5, 5)
                page.wait_for_timeout(150)
                page.evaluate("() => { window.__arrHandles = []; HX.arrange.dirty = true; }")
                page.wait_for_timeout(350)
                sel = page.evaluate("() => (HX.selectedClipIds ? HX.selectedClipIds() : []).length")
                self.assertEqual(sel, 0, "test precondition: no clip may be selected")
                self.assertEqual(page.evaluate("() => HX.arrange.hover"), None)
                rest = page.evaluate("() => window.__arrHandles.length")
                self.assertEqual(rest, 0, f"fade handles must be invisible at rest, saw {rest} handle outlines")

                # Find an audio clip under the pointer by sweeping the lanes with real hover hit-testing.
                spot = page.evaluate("""() => {
                    const w = document.querySelector('.arr-lanes'), b = w.getBoundingClientRect();
                    for (let y = b.top + 6; y < b.bottom - 4; y += 6) {
                        for (let x = b.left + 6; x < b.right - 4; x += 12) {
                            w.dispatchEvent(new MouseEvent('mousemove', { clientX: x, clientY: y, bubbles: true }));
                            const id = HX.arrange.hover;
                            if (!id) continue;
                            const f = HX.findClip(id);
                            if (f && f.clip.kind === 'audio') return { x, y, id };
                        }
                    }
                    return null;
                }""")
                self.assertIsNotNone(spot, "could not find a hoverable audio clip in the demo project")
                page.mouse.move(5, 5)
                page.wait_for_timeout(150)
                page.mouse.move(spot["x"], spot["y"])
                page.wait_for_timeout(150)
                page.evaluate("() => { window.__arrHandles = []; HX.arrange.dirty = true; }")
                page.wait_for_timeout(350)
                self.assertEqual(page.evaluate("() => HX.arrange.hover"), spot["id"])
                hov = page.evaluate("() => window.__arrHandles.length")
                self.assertGreaterEqual(hov, 2, f"hovering clip {spot['id']} must show its fade-in and fade-out handles, saw {hov}")

                # Leaving the clip hides them again.
                page.mouse.move(5, 5)
                page.wait_for_timeout(150)
                page.evaluate("() => { window.__arrHandles = []; HX.arrange.dirty = true; }")
                page.wait_for_timeout(350)
                self.assertEqual(page.evaluate("() => window.__arrHandles.length"), 0, "fade handles must disappear when the pointer leaves the clip")
            finally:
                browser.close()

    # ------------------------------------------------------------------ 6. no clipped buttons across views / modes / themes / sizes
    def test_no_clipped_button_text_across_views_modes_themes_and_sizes(self) -> None:
        from playwright.sync_api import sync_playwright

        scan_js = """(ctx) => {
            const vis = (el) => {
                if (!el || el.hidden) return false;
                for (let n = el; n && n !== document.body; n = n.parentElement) {
                    const cs = getComputedStyle(n);
                    if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden) return false;
                    if (n.getAttribute && n.getAttribute('aria-hidden') === 'true') return false;
                }
                const r = el.getBoundingClientRect();
                return r.width > 0.5 && r.height > 0.5 && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
            };
            const inClosedPop = (el) => !!el.closest('.top-pop:not(.open), .pop:not(.open), [role="menu"]:not(.open), dialog:not([open]), .modal:not(.open)');
            const bad = [];
            let scanned = 0;
            const sel = '.topbar button, .appbar button, .rv-bar button, #assistant button, .arr-top button, .toolbar button, [class*="toolbar"] button, .th button, .strip button, #emulatorToolbar button';
            for (const b of document.querySelectorAll(sel)) {
                if (!vis(b) || inClosedPop(b)) continue;
                const txt = (b.textContent || '').trim();
                if (!txt) continue;
                scanned++;
                if (b.scrollWidth > b.clientWidth + 2) {
                    bad.push(`${b.id ? '#' + b.id : b.tagName.toLowerCase() + '.' + String(b.className).trim().split(/\\s+/).join('.')} "${txt.slice(0, 24)}" sw=${b.scrollWidth} cw=${b.clientWidth} [${ctx}]`);
                }
            }
            return { bad, scanned };
        }"""
        with sync_playwright() as p:
            offenders = []
            for vw, vh in ((1440, 900), (1280, 800)):
                browser, page = self._open_page(p, vw, vh)
                try:
                    cases = [
                        ("arrange", "advanced", "dark"), ("mixer", "advanced", "dark"), ("session", "advanced", "dark"), ("review", "advanced", "dark"),
                        ("arrange", "simple", "dark"), ("arrange", "advanced", "light"), ("mixer", "advanced", "light"),
                    ]
                    for view, mode, theme in cases:
                        self._set_theme(page, theme)
                        page.evaluate(
                            "([v, m]) => { if (HX.layoutMode) HX.layoutMode.set(m); HX.setView(v); if (HX.reflowToolbars) HX.reflowToolbars(); document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove()); }",
                            [view, mode],
                        )
                        page.wait_for_timeout(250)
                        res = page.evaluate(scan_js, f"{view}/{mode}/{theme}/{vw}x{vh}")
                        self.assertGreater(res["scanned"], 5, f"scan found almost no labelled buttons in {view}/{mode}/{theme}/{vw}x{vh}: {res}")
                        offenders += res["bad"]
                finally:
                    browser.close()
            uniq = sorted(set(offenders))
            self.assertFalse(uniq, "clipped button text (scrollWidth > clientWidth + 2):\n  " + "\n  ".join(uniq))


    # ── Wave 41 (Milestone 7): DJ/Looper/Modular buttons, whole-row Session grid, device header scale ──
    _VIEW_BTN_CLIP_JS = """(view) => {
        const vis = (el) => {
            for (let n = el; n && n !== document.body; n = n.parentElement) {
                const cs = getComputedStyle(n);
                if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden) return false;
            }
            const r = el.getBoundingClientRect();
            return r.width > 0.5 && r.height > 0.5 && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
        };
        const root = document.getElementById('view' + view.charAt(0).toUpperCase() + view.slice(1));
        const bad = [];
        let scanned = 0;
        for (const b of (root ? root.querySelectorAll('button') : [])) {
            if (!vis(b)) continue;
            const txt = (b.textContent || '').trim();
            if (!txt) continue;
            scanned++;
            if (b.scrollWidth > b.clientWidth + 2) bad.push(`${view}: "${txt.slice(0, 24)}" .${String(b.className).trim().split(/\\s+/).join('.')} sw=${b.scrollWidth} cw=${b.clientWidth}`);
        }
        return { scanned, bad };
    }"""

    def test_dj_looper_modular_have_zero_clipped_buttons(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            offenders = []
            for vw, vh in ((1440, 900), (1280, 800)):
                browser, page = self._open_page(p, vw, vh)
                try:
                    for theme in ("dark", "light"):
                        self._set_theme(page, theme)
                        for view in ("dj", "looper", "modular"):
                            page.evaluate("(v) => { HX.setView(v); document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove()); }", view)
                            page.wait_for_timeout(250)
                            res = page.evaluate(self._VIEW_BTN_CLIP_JS, view)
                            self.assertGreater(res["scanned"], 20, f"{view} {theme} {vw}x{vh}: scan found too few labelled buttons: {res}")
                            offenders += [f"{b} [{theme} {vw}x{vh}]" for b in res["bad"]]
                finally:
                    browser.close()
            self.assertFalse(offenders, "clipped button text in DJ/Looper/Modular:\n  " + "\n  ".join(sorted(set(offenders))))

    def test_session_scene_grid_shows_whole_rows_only(self) -> None:
        """When the scenes overflow, no sliver of a cut-off scene may peek above the pinned stop row."""
        from playwright.sync_api import sync_playwright

        js = """() => {
            const sb = document.querySelector('#viewSession .sg-scroll');
            const g = sb && sb.querySelector('.sg-grid');
            const stop = g && g.querySelector('.stoprow');
            const hdr = g && g.querySelector('.col-h');
            if (!sb || !stop || !hdr) return null;
            sb.scrollTop = 0;
            const top = hdr.getBoundingClientRect().bottom, bottom = stop.getBoundingClientRect().top;
            const rows = [...g.querySelectorAll('.scene')].map(e => e.getBoundingClientRect()).filter(r => r.height > 0);
            const partial = rows.filter(r => r.top < bottom - 0.5 && r.bottom > bottom + 0.5).map(r => [Math.round(r.top), Math.round(r.bottom)]);
            return { n: rows.length, partial, stopTop: Math.round(bottom), overflow: sb.scrollHeight > sb.clientHeight + 1 };
        }"""
        with sync_playwright() as p:
            for vw, vh in ((1440, 900), (1280, 800), (1920, 1080)):
                browser, page = self._open_page(p, vw, vh)
                try:
                    page.evaluate("() => { HX.setView('session'); if (HX.fitSession) HX.fitSession({ auto: true }); }")
                    page.wait_for_timeout(350)
                    res = page.evaluate(js)
                    self.assertIsNotNone(res, f"session grid not found at {vw}x{vh}")
                    self.assertGreater(res["n"], 0)
                    self.assertEqual(res["partial"], [], f"{vw}x{vh}: a scene row is cut by the stop row: {res}")
                finally:
                    browser.close()

    def test_device_header_title_on_chrome_type_scale(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_page(p)
            try:
                page.evaluate("""() => {
                    HX.setView('arrange');
                    const app = document.getElementById('app');
                    if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
                    if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
                    const db = document.querySelector('#devices [data-b="devices"]'); if (db) db.click();
                }""")
                page.wait_for_timeout(300)
                res = page.evaluate("""() => {
                    const head = document.querySelector('#devices .dev-head');
                    const t = head && head.querySelector('.t'), sub = document.getElementById('devSub');
                    if (!head || !t) return null;
                    return { head: head.getBoundingClientRect().height, t: parseFloat(getComputedStyle(t).fontSize),
                             sub: sub ? parseFloat(getComputedStyle(sub).fontSize) : 0 };
                }""")
                self.assertIsNotNone(res, "device header not rendered")
                self.assertLessEqual(res["t"], 15.0, f"device header title too large for its bar: {res}")
                self.assertGreaterEqual(res["t"], 10.5, res)
                self.assertLessEqual(res["sub"], res["t"], f"subtitle must not outsize the title: {res}")
                self.assertGreaterEqual(res["sub"], 10.5, res)
            finally:
                browser.close()

    # ── Wave 44 (Milestone 8): Looper rows, single Review key link, Simple automation lanes, all-view clipping ──
    def test_looper_rows_5_to_8_visible_without_assistant_crowding(self) -> None:
        from playwright.sync_api import sync_playwright

        js = """() => {
            const as = document.getElementById('assistant');
            const asShown = !!(as && getComputedStyle(as).display !== 'none' && as.getBoundingClientRect().height > 2);
            const con = document.querySelector('#viewLooper .lp-console');
            const cards = [...document.querySelectorAll('#viewLooper .lp-card')];
            if (!con || cards.length !== 8) return null;
            const cr = con.getBoundingClientRect();
            const heads = cards.map(c => { const h = c.querySelector('.lp-card-head'); const r = h.getBoundingClientRect(); const cb = c.getBoundingClientRect();
                const over = [...h.querySelectorAll('*')].filter(e => { const er = e.getBoundingClientRect(); return er.width > 0 && er.right > cb.right - 1; }).length;
                return { h: Math.round(r.height), over }; });
            return { asShown, conBottom: Math.round(cr.bottom), lastBottom: Math.round(Math.max(...cards.map(c => c.getBoundingClientRect().bottom))),
                     scrolls: con.scrollHeight > con.clientHeight + 1, heads };
        }"""
        with sync_playwright() as p:
            # Wave 46: the short-screen header compaction keeps loops 5-8 fully on screen at 1280x800 and 1366x768 too
            for vw, vh, must_fit in ((1440, 900, True), (1920, 1080, True), (1280, 800, True), (1366, 768, True)):
                browser, page = self._open_page(p, vw, vh)
                try:
                    page.evaluate("() => { HX.setView('looper'); document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove()); }")
                    page.wait_for_timeout(450)
                    if must_fit:
                        self._settle(page, f"() => {{ const r = ({js})(); return r && r.lastBottom <= r.conBottom + 1; }}")
                    res = page.evaluate(js)
                    self.assertIsNotNone(res, f"looper deck not mounted at {vw}x{vh}")
                    self.assertFalse(res["asShown"], f"{vw}x{vh}: the Assistant must stay collapsed in Looper so it never crowds the deck: {res}")
                    for i, hd in enumerate(res["heads"]):
                        self.assertLessEqual(hd["h"], 24, f"{vw}x{vh}: loop {i + 1} card header wraps to two lines: {res['heads']}")
                        self.assertEqual(hd["over"], 0, f"{vw}x{vh}: loop {i + 1} card header spills past the card edge: {res['heads']}")
                    if must_fit:
                        self.assertLessEqual(res["lastBottom"], res["conBottom"] + 1, f"{vw}x{vh}: loops 5-8 must be fully on screen: {res}")
                finally:
                    browser.close()

    def test_short_window_keeps_the_view_clear_of_the_docked_assistant(self) -> None:
        """A 1024x640 window at 150% (or 800x600 at 125%) leaves about 200 px between the bars. The docked
        Assistant used to keep its 180 px there, so the view row shrank to 20 px and the Remix page was drawn
        under the chat. In a window that short the Assistant folds to its one-line bar instead."""
        from playwright.sync_api import sync_playwright

        js = """() => {
            document.querySelectorAll('.tour-offer, .tour-nudge, .toast, #su-banner').forEach(e => e.remove());
            const a = document.getElementById('app'), m = document.getElementById('main'), b = document.getElementById('bottomRow');
            const mr = m.getBoundingClientRect(), br = b.getBoundingClientRect();
            const x = mr.left + mr.width / 2, y = mr.top + Math.max(1, Math.min(mr.height, br.top - mr.top) / 2);
            const hit = document.elementFromPoint(x, y);
            return { cls: a.className, room: Math.round(br.top - mr.top), mainBottom: Math.round(mr.bottom), barTop: Math.round(br.top),
                     barH: Math.round(br.height), hitsView: !!(hit && m.contains(hit)), hit: hit ? (hit.id || hit.className || hit.tagName) : null };
        }"""
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                for css_w, css_h, zoom, short in ((683, 427, 1.5, True), (640, 480, 1.25, True), (1440, 900, 1.0, False)):
                    ctx = browser.new_context(viewport={"width": css_w, "height": css_h}, device_scale_factor=zoom)
                    page = ctx.new_page()
                    page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && HX.emulator && HX.enterDemo", timeout=15000)
                    page.evaluate("() => HX.enterDemo()")
                    for view in ("remix", "mixer"):
                        page.evaluate("(v) => { HX.setView(v); document.querySelectorAll('.tour-offer, .tour-nudge, .toast, #su-banner').forEach(e => e.remove()); }", view)
                        self._settle(page, "() => { const a = document.getElementById('app'); return a && a.classList.contains('as-bottom-dock'); }")
                        page.wait_for_timeout(400)
                        res = page.evaluate(js)
                        where = f"{round(css_w * zoom)}x{round(css_h * zoom)} at {round(zoom * 100)}%, {view}"
                        self.assertIn("as-bottom-dock", res["cls"], f"{where}: expected the Assistant docked at the bottom: {res}")
                        if short:
                            self.assertIn("as-solo-compact", res["cls"], f"{where}: the Assistant should fold to its bar: {res}")
                            self.assertGreaterEqual(res["room"], 120, f"{where}: the view gets too little height: {res}")
                            self.assertLessEqual(res["mainBottom"], res["barTop"] + 1, f"{where}: the view is drawn under the Assistant: {res}")
                            self.assertTrue(res["hitsView"], f"{where}: a click in the view lands on {res['hit']}: {res}")
                        else:
                            self.assertNotIn("as-solo-compact", res["cls"], f"{where}: a tall window keeps the open Assistant: {res}")
                            self.assertGreaterEqual(res["barH"], 140, f"{where}: the open Assistant lost its height: {res}")
                    ctx.close()
            finally:
                browser.close()

    def test_session_bar_controls_stay_whole_and_apart_on_a_narrow_page(self) -> None:
        """800x600 at 150% (or 1024x640 at 200%) gives a page under 600 px wide. The Session bar's track-width
        group used to shrink below its own slider and Fit button there, so Fit slid under the Mixer / Sends
        group and a click on it hit that group. Each control now keeps its size and the rest goes in More."""
        from playwright.sync_api import sync_playwright

        js = """() => {
            document.querySelectorAll('.tour-offer, .tour-nudge, .toast, #su-banner').forEach(e => e.remove());
            const bar = document.querySelector('#viewSession .sg-bar');
            if (!bar) return null;
            const br = bar.getBoundingClientRect();
            const shown = [...bar.querySelectorAll('button, input')].filter(e => {
                const r = e.getBoundingClientRect();
                return r.width > 0 && r.height > 0 && !e.closest('.hx-more-pop') && r.left < br.right - 1;
            });
            const boxes = shown.map(e => { const r = e.getBoundingClientRect();
                return { n: e.id || (e.textContent || '').trim().slice(0, 16) || e.className, l: r.left, r: r.right, t: r.top, b: r.bottom }; });
            const overlaps = [];
            for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
                const a = boxes[i], c = boxes[j];
                const w = Math.min(a.r, c.r) - Math.max(a.l, c.l), h = Math.min(a.b, c.b) - Math.max(a.t, c.t);
                if (w > 2 && h > 2) overlaps.push(a.n + ' / ' + c.n);
            }
            const fit = document.getElementById('sesWidthFitBtn'), fr = fit.getBoundingClientRect();
            const hit = document.elementFromPoint(fr.left + fr.width / 2, fr.top + fr.height / 2);
            const ctl = fit.closest('.hx-width-ctl').getBoundingClientRect();
            return { overlaps, fitHit: !!(hit && fit.contains(hit)), hit: hit ? (hit.id || hit.className) : null,
                     fitInside: fr.right <= ctl.right + 1 };
        }"""
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                for css_w, css_h, zoom in ((533, 400, 1.5), (512, 320, 2.0)):
                    ctx = browser.new_context(viewport={"width": css_w, "height": css_h}, device_scale_factor=zoom)
                    page = ctx.new_page()
                    page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && HX.emulator && HX.enterDemo", timeout=15000)
                    page.evaluate("() => { HX.enterDemo(); HX.setView('session'); }")
                    self._settle(page, "() => !!document.getElementById('sesWidthFitBtn') && document.getElementById('sesWidthFitBtn').getBoundingClientRect().width > 0")
                    page.wait_for_timeout(500)
                    res = page.evaluate(js)
                    where = f"{round(css_w * zoom)}x{round(css_h * zoom)} at {round(zoom * 100)}%"
                    self.assertIsNotNone(res, f"{where}: Session bar not found")
                    self.assertEqual(res["overlaps"], [], f"{where}: Session bar controls overlap: {res}")
                    self.assertTrue(res["fitInside"], f"{where}: Fit spills out of the track-width group: {res}")
                    self.assertTrue(res["fitHit"], f"{where}: a click on Fit lands on {res['hit']}: {res}")
                    ctx.close()
            finally:
                browser.close()

    def test_mixer_more_button_stays_on_the_page_beside_a_side_assistant(self) -> None:
        """800x600 at 125% with the Assistant docked at the side leaves the Mixer a 360 px bar. Its track-width
        group (label, slider, readout, Fit) stayed 313 px wide, so More \u25be was pushed past the window's right
        edge, out of reach. In a bar that narrow the label and readout step aside, as in the Session bar."""
        from playwright.sync_api import sync_playwright

        js = """() => {
            document.querySelectorAll('.tour-offer, .tour-nudge, .toast, #su-banner').forEach(e => e.remove());
            const more = document.querySelector('#viewMixer .mx-bar .hx-more-btn');
            if (!more || !more.getBoundingClientRect().width) return null;
            const r = more.getBoundingClientRect();
            const hit = document.elementFromPoint(Math.min(innerWidth - 1, r.left + r.width / 2), r.top + r.height / 2);
            const bar = more.closest('.mx-bar');
            return { right: Math.round(r.right), vw: innerWidth, hits: !!(hit && more.contains(hit)), hit: hit ? (hit.id || hit.className) : null,
                     barOver: bar.scrollWidth - bar.clientWidth, side: !document.getElementById('app').classList.contains('as-bottom-dock') };
        }"""
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                for css_w, css_h, zoom in ((640, 480, 1.25), (640, 400, 2.0)):
                    ctx = browser.new_context(viewport={"width": css_w, "height": css_h}, device_scale_factor=zoom)
                    page = ctx.new_page()
                    page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && HX.emulator && HX.enterDemo && HX.toggleAssistantBottomDock", timeout=15000)
                    page.evaluate("() => { HX.enterDemo(); HX.setView('mixer'); HX.toggleAssistantBottomDock(false, true); const a = document.getElementById('app'); if (a.classList.contains('dock-min')) HX.toggleDock(); }")
                    self._settle(page, "() => { const m = document.querySelector('#viewMixer .mx-bar .hx-more-btn'); return !!m && m.getBoundingClientRect().right <= innerWidth + 1; }")
                    page.wait_for_timeout(300)
                    res = page.evaluate(js)
                    where = f"{round(css_w * zoom)}x{round(css_h * zoom)} at {round(zoom * 100)}%"
                    self.assertIsNotNone(res, f"{where}: the Mixer bar's More button is missing")
                    self.assertTrue(res["side"], f"{where}: expected the Assistant docked at the side: {res}")
                    self.assertLessEqual(res["right"], res["vw"] + 1, f"{where}: More \u25be runs past the window edge: {res}")
                    self.assertTrue(res["hits"], f"{where}: a click on More \u25be lands on {res['hit']}: {res}")
                    ctx.close()
            finally:
                browser.close()

    # ── Review fixes for the folded Assistant bar and the Mixer bar (both engines) ──────────────────────────────

    _NO_TOUR = "try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}"
    _ROOM_JS = """() => {
        document.querySelectorAll('.tour-offer, .tour-nudge, .toast, #su-banner').forEach(e => e.remove());
        const a = document.getElementById('app'), m = document.getElementById('main'), b = document.getElementById('bottomRow');
        const mr = m.getBoundingClientRect(), br = b.getBoundingClientRect();
        return { compact: a.classList.contains('as-solo-compact'), docked: a.classList.contains('as-bottom-dock'),
                 room: Math.round(br.top - mr.top), mainBottom: Math.round(mr.bottom), barTop: Math.round(br.top) };
    }"""

    def _engines(self, p):
        """(name, browser) for Chromium and for WebKit (the engine of the Mac app); WebKit is skipped only where it isn't installed."""
        for name in ("chromium", "webkit"):
            try:
                browser = getattr(p, name).launch(headless=True)
            except Exception:
                if name == "chromium":
                    try:
                        browser = p.chromium.launch(channel="chrome", headless=True)
                    except Exception:
                        raise
                else:
                    continue
            yield name, browser

    def _demo_page(self, browser, width, height, zoom=1.0, view="remix"):
        ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=zoom)
        page = ctx.new_page()
        page.add_init_script(self._NO_TOUR)
        page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
        page.wait_for_function("() => window.HX && HX.emulator && HX.enterDemo && HX.setUiZoomPct", timeout=15000)
        page.evaluate("(v) => { HX.enterDemo(); HX.setView(v); }", view)
        self._settle(page, "() => { const a = document.getElementById('app'); return a && a.classList.contains('as-bottom-dock'); }")
        page.wait_for_timeout(400)
        return ctx, page

    def _room(self, page, wait=350):
        page.wait_for_timeout(wait)
        return page.evaluate(self._ROOM_JS)

    def test_changing_the_ui_zoom_folds_or_opens_the_assistant_to_fit(self) -> None:
        """The Zoom menu changes how much room the view has, but only a window resize re-checked it: at 130% the
        open Assistant stayed and the view was drawn 28 px under it; back at 70% the Assistant stayed folded."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            for eng, browser in self._engines(p):
                try:
                    ctx, page = self._demo_page(browser, 1024, 520)
                    page.evaluate("() => HX.setUiZoomPct(70)")
                    res = self._room(page)
                    self.assertFalse(res["compact"], f"{eng}: 70% in 1024x520 has room for the open Assistant: {res}")
                    self.assertLessEqual(res["mainBottom"], res["barTop"] + 1, f"{eng}: 70%: {res}")
                    page.evaluate("() => HX.setUiZoomPct(130)")
                    res = self._room(page)
                    self.assertTrue(res["compact"], f"{eng}: after Zoom 130% the Assistant should fold: {res}")
                    self.assertLessEqual(res["mainBottom"], res["barTop"] + 1, f"{eng}: 130%: the view is under the Assistant: {res}")
                    page.evaluate("() => HX.setUiZoomPct(70)")
                    res = self._room(page)
                    self.assertFalse(res["compact"], f"{eng}: back at 70% the Assistant should open again: {res}")
                    ctx.close()
                finally:
                    browser.close()

    def test_opening_the_assistant_in_a_short_window_does_not_stick(self) -> None:
        """Opening the folded Assistant on purpose must work, and must not leave the next short window crushed:
        short -> open -> tall -> short folds again, and an Assistant opened on Review is not open on Remix."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            for eng, browser in self._engines(p):
                try:
                    ctx, page = self._demo_page(browser, 683, 427, 1.5)
                    res = self._room(page)
                    self.assertTrue(res["compact"], f"{eng}: a short window starts folded: {res}")
                    page.click(".assistant.as-compact-bar .as-title-btn")
                    res = self._room(page)
                    self.assertFalse(res["compact"], f"{eng}: a click on the folded bar opens the Assistant: {res}")
                    page.set_viewport_size({"width": 1440, "height": 900})
                    res = self._room(page, 500)
                    self.assertFalse(res["compact"], f"{eng}: a tall window keeps it open: {res}")
                    page.set_viewport_size({"width": 683, "height": 427})
                    res = self._room(page, 500)
                    self.assertTrue(res["compact"], f"{eng}: short again should fold again, not draw the view under the chat: {res}")
                    self.assertLessEqual(res["mainBottom"], res["barTop"] + 1, f"{eng}: view under the Assistant: {res}")
                    # opened on Review (its Advanced layout: the guided one has no Assistant bar), then another page in the same short window
                    page.evaluate("() => { HX.guidedReview.setLayout('advanced', { localOnly: true }); HX.setView('review'); }")
                    res = self._room(page)
                    self.assertTrue(res["compact"], f"{eng}: Review starts folded: {res}")
                    page.click(".assistant.as-compact-bar .as-title-btn")
                    res = self._room(page)
                    self.assertFalse(res["compact"], f"{eng}: Review: opened: {res}")
                    page.evaluate("() => HX.setView('remix')")
                    res = self._room(page, 500)
                    self.assertTrue(res["compact"], f"{eng}: Remix was never opened, so it starts folded: {res}")
                    self.assertGreaterEqual(res["room"], 100, f"{eng}: Remix is crushed: {res}")
                    ctx.close()
                finally:
                    browser.close()

    def test_the_toolbars_of_a_daw_look_alike_layout_count_toward_the_view_room(self) -> None:
        """In the DAW look-alike layouts (Logic and the others) the top bar is hidden and their own toolbar (42 px) and tracks bar (26 px)
        sit above the view. The short-window check left them out, so the open Assistant stayed and covered the view."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            for eng, browser in self._engines(p):
                try:
                    for emu, w, h in (("logic", 1024, 475), ("gb", 1024, 470)):
                        ctx, page = self._demo_page(browser, w, h)
                        page.evaluate("(e) => HX.emulator.set(e)", emu)
                        page.evaluate("() => HX.setView('remix')")
                        res = self._room(page, 600)
                        where = f"{eng} {emu} {w}x{h}"
                        self.assertTrue(res["docked"], f"{where}: {res}")
                        self.assertLessEqual(res["mainBottom"], res["barTop"] + 1, f"{where}: the view is drawn under the Assistant: {res}")
                        self.assertGreaterEqual(res["room"], 120, f"{where}: {res}")
                        ctx.close()
                finally:
                    browser.close()

    def test_mixer_more_button_stays_on_the_page_without_container_queries(self) -> None:
        """Safari 15.6 (macOS 12) ignores @container rules. The stylesheet's own `@supports not (container-type)`
        fallback must then keep the Mixer's More button on the page beside a side-docked Assistant. Simulated by
        removing the @container rules and lifting the fallback block, as that Safari does."""
        from playwright.sync_api import sync_playwright

        no_container_js = r"""() => {
            let dropped = 0, lifted = 0;
            const walk = (owner) => {
                let rules; try { rules = owner.cssRules; } catch (e) { return; }
                for (let i = rules.length - 1; i >= 0; i--) {
                    const r = rules[i], kind = r.constructor.name;
                    if (kind === 'CSSContainerRule') { owner.deleteRule(i); dropped++; continue; }
                    if (kind === 'CSSSupportsRule' && /not\s*\(\s*container-type/.test(r.conditionText)) {
                        const inner = [...r.cssRules].map((x) => x.cssText);
                        owner.deleteRule(i);
                        inner.forEach((t, k) => { try { owner.insertRule(t, i + k); lifted++; } catch (e) {} });
                        continue;
                    }
                    if (r.cssRules && kind !== 'CSSStyleRule') walk(r);
                }
            };
            for (const sh of document.styleSheets) walk(sh);
            return { dropped, lifted };
        }"""
        probe = """() => {
            const more = document.querySelector('#viewMixer .mx-bar .hx-more-btn');
            if (!more || !more.getBoundingClientRect().width) return null;
            const r = more.getBoundingClientRect();
            const lbl = document.querySelector('#viewMixer .mx-bar .hx-width-lbl');
            return { right: Math.round(r.right), vw: innerWidth, lblShown: !!(lbl && lbl.getBoundingClientRect().width > 0),
                     side: !document.getElementById('app').classList.contains('as-bottom-dock') };
        }"""
        with sync_playwright() as p:
            for eng, browser in self._engines(p):
                try:
                    ctx = browser.new_context(viewport={"width": 640, "height": 480}, device_scale_factor=1.25)
                    page = ctx.new_page()
                    page.add_init_script(self._NO_TOUR)
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && HX.emulator && HX.enterDemo && HX.toggleAssistantBottomDock", timeout=15000)
                    state = page.evaluate(no_container_js)
                    self.assertGreater(state["dropped"], 10, f"{eng}: the simulation should remove the @container rules: {state}")
                    self.assertGreater(state["lifted"], 5, f"{eng}: and lift the fallback block: {state}")
                    page.evaluate("() => { HX.enterDemo(); HX.setView('mixer'); HX.toggleAssistantBottomDock(false, true); const a = document.getElementById('app'); if (a.classList.contains('dock-min')) HX.toggleDock(); }")
                    self._settle(page, "() => { const m = document.querySelector('#viewMixer .mx-bar .hx-more-btn'); return !!m && m.getBoundingClientRect().right <= innerWidth + 1; }")
                    page.wait_for_timeout(400)
                    res = page.evaluate(probe)
                    self.assertIsNotNone(res, f"{eng}: the Mixer bar's More button is missing")
                    self.assertTrue(res["side"], f"{eng}: expected the Assistant docked at the side: {res}")
                    self.assertFalse(res["lblShown"], f"{eng}: the width label should step aside on a narrow bar: {res}")
                    self.assertLessEqual(res["right"], res["vw"] + 1, f"{eng}: More runs past the window edge without container queries: {res}")
                    ctx.close()
                finally:
                    browser.close()

    def test_folded_assistant_bar_names_its_controls_and_tab_does_not_open_it(self) -> None:
        """The folded bar is in every short window now. Its buttons say whether the drawer is open and which part it
        controls, its message box has a name, and moving through the page with Tab does not pop the drawer open."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            for eng, browser in self._engines(p):
                try:
                    ctx, page = self._demo_page(browser, 683, 427, 1.5)
                    info = page.evaluate("""() => {
                        const t = document.querySelector('.assistant .as-title-btn'), x = document.getElementById('asExpandBtn');
                        const i = document.querySelector('.assistant .as-input input');
                        const ok = (b) => { const id = b && b.getAttribute('aria-controls'); return !!(id && document.getElementById(id)); };
                        return { compact: document.getElementById('app').classList.contains('as-solo-compact'),
                                 titleExp: t.getAttribute('aria-expanded'), titleCtl: ok(t), btnExp: x.getAttribute('aria-expanded'), btnCtl: ok(x),
                                 inputLabel: i.getAttribute('aria-label') || '', section: document.getElementById('assistant').getAttribute('aria-label') || '' };
                    }""")
                    self.assertTrue(info["compact"], f"{eng}: {info}")
                    self.assertEqual(info["titleExp"], "false", f"{eng}: {info}")
                    self.assertEqual(info["btnExp"], "false", f"{eng}: {info}")
                    self.assertTrue(info["titleCtl"] and info["btnCtl"], f"{eng}: aria-controls must name an element: {info}")
                    self.assertTrue(info["inputLabel"].strip(), f"{eng}: the message box needs a name: {info}")
                    self.assertTrue(info["section"].strip(), f"{eng}: {info}")
                    # Tab onto the message box: the bar stays folded
                    page.evaluate("() => document.querySelector('.assistant .as-input input').focus()")
                    page.wait_for_timeout(300)
                    self.assertTrue(page.evaluate("() => document.getElementById('app').classList.contains('as-solo-compact')"),
                                    f"{eng}: focusing the message box must not open the drawer")
                    # typing opens it, and the buttons then say so
                    page.keyboard.type("hi")
                    page.wait_for_timeout(300)
                    after = page.evaluate("""() => ({ compact: document.getElementById('app').classList.contains('as-solo-compact'),
                        titleExp: document.querySelector('.assistant .as-title-btn').getAttribute('aria-expanded'),
                        btnExp: document.getElementById('asExpandBtn').getAttribute('aria-expanded') })""")
                    self.assertFalse(after["compact"], f"{eng}: typing should open the drawer: {after}")
                    self.assertEqual((after["titleExp"], after["btnExp"]), ("true", "true"), f"{eng}: {after}")
                    ctx.close()
                finally:
                    browser.close()

    def test_modular_module_names_print_above_patch_cables(self) -> None:
        """Wave 46: a cord resting across a second-row faceplate (DLY-2, CHAMBER REVERB) never hides the module name.
        The cable canvas is made hit-testable for the probe, so elementFromPoint reports the true paint order."""
        from playwright.sync_api import sync_playwright

        js = """() => {
            const cv = document.querySelector('#viewModular .mr-cable-canvas');
            if (!cv) return null;
            const prev = cv.style.pointerEvents; cv.style.pointerEvents = 'auto';
            const out = [];
            for (const t of document.querySelectorAll('#viewModular .mr-mod-head .mr-mod-title, #viewModular .mr-mod-head .mr-mod-code')) {
                const r = t.getBoundingClientRect();
                if (r.width < 2 || r.height < 2) continue;
                const cr = cv.getBoundingClientRect();
                if (r.top < cr.top || r.bottom > cr.bottom) continue;
                const pts = [[r.left + 3, r.top + r.height / 2], [r.left + r.width / 2, r.top + r.height / 2], [r.right - 3, r.top + r.height / 2]];
                const hidden = pts.filter(([x, y]) => document.elementFromPoint(x, y) === cv).length;
                out.push({ t: t.textContent.trim(), hidden });
            }
            cv.style.pointerEvents = prev;
            return out;
        }"""
        with sync_playwright() as p:
            for vw, vh in ((1440, 900), (1280, 800)):
                browser, page = self._open_page(p, vw, vh)
                try:
                    page.evaluate("() => { HX.setView('modular'); document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove()); }")
                    page.wait_for_timeout(700)
                    page.evaluate("() => document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove())")
                    res = page.evaluate(js)
                    self.assertIsNotNone(res, f"{vw}x{vh}: modular cable canvas not mounted")
                    names = [r["t"].upper() for r in res]
                    self.assertTrue(any("DLY" in n for n in names) and any("CHAMBER" in n for n in names), f"{vw}x{vh}: second-row titles not on screen: {names}")
                    hidden = [r for r in res if r["hidden"]]
                    self.assertEqual(hidden, [], f"{vw}x{vh}: module names painted under the patch-cable layer: {hidden}")
                finally:
                    browser.close()

    def test_review_says_what_measured_the_song_and_who_listens(self) -> None:
        """Review used to offer ten "AI scanners" that nothing ran. One row now says what is true in each case, on one line on
        a computer, and the window that sets the Listener up fits and gives the keyboard back."""
        from playwright.sync_api import sync_playwright

        look = """() => { const b = document.getElementById('rvListenBar'), r = (e) => e.getBoundingClientRect();
            const kids = [...b.querySelectorAll('.rv-lst-part span, .rv-listener-ctls .btn')];
            return { text: b.innerText.replace(/\\s+/g, ' ').trim(), buttons: [...b.querySelectorAll('button')].map(e => e.textContent.trim()), h: r(b).height,
                cut: kids.filter(e => e.scrollWidth > e.clientWidth + 1 || r(e).right > r(b).right + 1).map(e => e.textContent.trim()),
                rows: new Set([...b.querySelectorAll('b, .btn')].map(e => Math.round((r(e).top + r(e).height / 2) / 8))).size }; }"""
        draw = """(o) => { HX.emit('chat-settings', { listen: { provider: o.provider, options: [
                { id: 'gemini', label: 'Google Gemini', model: 'gemini-4-carbon', keys_at: 'aistudio.google.com/apikey', has_key: o.key, key_hint: '', picks: [{ id: 'gemini-4-carbon', note: 'the best ear' }], local: false },
                { id: 'local', label: 'Local Offline', model: 'gemma', keys_at: '', has_key: true, picks: [], local: true }] } });
            document.getElementById('rvListenBar').replaceWith(HX.listener.bar({ dir: o.dir, demo: o.demo })); }"""
        with sync_playwright() as p:
            for vw, vh in ((1440, 900), (1280, 800), (1024, 720), (390, 844)):
                browser, page = self._open_page(p, vw, vh)
                try:
                    page.evaluate("() => { HX.guidedReview.setLayout('advanced', { localOnly: true }); HX.setView('review'); document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove()); }")
                    page.wait_for_timeout(500)
                    demo = page.evaluate(look)
                    self.assertIn("written examples", demo["text"])
                    self.assertEqual(demo["buttons"], ["About the Listener"])
                    seen = {"demo": demo}
                    for name, o in (("off", {"provider": "", "key": False, "dir": "/x"}), ("no key", {"provider": "gemini", "key": False, "dir": "/x"}),
                                    ("ready", {"provider": "gemini", "key": True, "dir": "/x"}), ("local", {"provider": "local", "key": False, "dir": "/x"})):
                        page.evaluate(draw, dict(o, demo=False))
                        seen[name] = page.evaluate(look)
                    self.assertIn("Off. Your audio stays on this computer.", seen["off"]["text"])
                    self.assertEqual(seen["off"]["buttons"], ["Set up a Listener…"])
                    self.assertIn("no key is saved", seen["no key"]["text"])
                    self.assertEqual(seen["no key"]["buttons"], ["Add its key…"])
                    self.assertIn("asks before anything is sent", seen["ready"]["text"])
                    self.assertEqual(seen["ready"]["buttons"], ["Ask the Listener…", "Change…"])
                    self.assertIn("on this computer", seen["local"]["text"])
                    for name, r in seen.items():
                        self.assertEqual(r["cut"], [], f"{vw}x{vh} {name}: cut off")
                        if vw >= 1024:
                            self.assertLessEqual(r["h"], 44, f"{vw}x{vh} {name}: more than one line")
                    page.keyboard.press("Tab")          # someone who works with the keyboard: only then does Enter belong to the button
                    page.focus("#btnSetupListener")
                    page.keyboard.press("Enter")
                    box = page.evaluate("() => { const r = document.querySelector('.rv-lst-box').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }")
                    self.assertTrue(box[0] >= 0 and box[1] >= 0 and box[2] <= vw and box[3] <= vh, f"{vw}x{vh}: the window leaves the screen {box}")
                    self.assertTrue(page.evaluate("() => !!document.activeElement.closest('.rv-lst-box')"))
                    page.keyboard.press("Escape")
                    self.assertTrue(page.evaluate("() => !document.querySelector('.rv-lst-box') && document.activeElement.id === 'btnSetupListener'"))
                finally:
                    browser.close()

    def test_simple_mode_hides_automation_shape_and_read_dropdowns(self) -> None:
        from playwright.sync_api import sync_playwright

        js = """() => {
            const vis = e => e.getBoundingClientRect().width > 0 && getComputedStyle(e).display !== 'none' && getComputedStyle(e).visibility !== 'hidden';
            return { lanes: [...document.querySelectorAll('.th.auto')].filter(vis).length,
                     shape: [...document.querySelectorAll('.th.auto .auto-shape')].filter(vis).length,
                     state: [...document.querySelectorAll('.th.auto .auto-state')].filter(vis).length };
        }"""
        with sync_playwright() as p:
            browser, page = self._open_page(p)
            try:
                page.evaluate("() => { HX.setView('arrange'); HX.auto.setMode(true); }")
                page.wait_for_timeout(400)
                adv = page.evaluate(js)
                self.assertGreater(adv["lanes"], 0, f"automation lanes did not open: {adv}")
                self.assertGreater(adv["state"], 0, f"Advanced mode must keep the automation Read/Write dropdowns: {adv}")
                page.evaluate("() => { HX.layoutMode.set('simple'); HX.setView('arrange'); HX.auto.setMode(true); }")
                page.wait_for_timeout(400)
                simple = page.evaluate(js)
                self.assertGreater(simple["lanes"], 0, f"Simple mode still shows the lanes themselves: {simple}")
                self.assertEqual((simple["shape"], simple["state"]), (0, 0), f"Simple mode must hide the Shape and Read dropdowns on automation lanes: {simple}")
            finally:
                browser.close()

    def test_zero_clipped_buttons_across_every_view_mode_and_theme(self) -> None:
        from playwright.sync_api import sync_playwright

        js = """(ctx) => {
            const vis = (el) => {
                for (let n = el; n && n !== document.body; n = n.parentElement) {
                    const cs = getComputedStyle(n);
                    if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden) return false;
                    if (n.getAttribute && n.getAttribute('aria-hidden') === 'true') return false;
                }
                const r = el.getBoundingClientRect();
                return r.width > 0.5 && r.height > 0.5 && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
            };
            const closed = (el) => !!el.closest('.top-pop:not(.open), .pop:not(.open), [role="menu"]:not(.open), dialog:not([open]), .modal:not(.open)');
            const bad = []; let scanned = 0;
            for (const b of document.querySelectorAll('button')) {
                if (!vis(b) || closed(b)) continue;
                const txt = (b.textContent || '').trim();
                if (!txt) continue;
                scanned++;
                if (b.scrollWidth > b.clientWidth + 2) bad.push(`"${txt.slice(0, 24)}" .${String(b.className).trim().split(/\\s+/).join('.')} sw=${b.scrollWidth} cw=${b.clientWidth} [${ctx}]`);
            }
            return { scanned, bad };
        }"""
        views = ("arrange", "session", "mixer", "review", "dj", "looper", "modular")
        with sync_playwright() as p:
            offenders = []
            for vw, vh in ((1440, 900), (1280, 800)):
                browser, page = self._open_page(p, vw, vh)
                try:
                    for emu, mode, theme in (("default", "advanced", "dark"), ("default", "simple", "dark"), ("default", "advanced", "light"), ("gb", "advanced", "light")):
                        page.evaluate("(e) => HX.emulator.set(e, { silent: true })", emu)
                        self._set_theme(page, theme)
                        for view in views:
                            page.evaluate(
                                "([v, m]) => { if (HX.layoutMode) HX.layoutMode.set(m); HX.setView(v); if (HX.reflowToolbars) HX.reflowToolbars(); document.querySelectorAll('.tour-nudge, .toast').forEach(e => e.remove()); }",
                                [view, mode],
                            )
                            page.wait_for_timeout(220)
                            ctx = f"{view}/{mode}/{theme}/{emu}/{vw}x{vh}"
                            res = page.evaluate(js, ctx)
                            self.assertGreater(res["scanned"], 5, f"scan found almost no labelled buttons in {ctx}: {res}")
                            offenders += res["bad"]
                finally:
                    browser.close()
            uniq = sorted(set(offenders))
            self.assertFalse(uniq, f"clipped button text in {len(uniq)} places:\n  " + "\n  ".join(uniq[:60]))

    def test_simple_mode_unified_single_row_topbar_at_1440_and_1280(self) -> None:
        """Wave 52/55: In native Simple Mode on desktop (>=1120px), Row 1 and Transport combine into one
        single-row bar with zero overflow or clipping; at 1024px the 2-row fallback keeps 1.1.1 visible."""
        from playwright.sync_api import sync_playwright

        js = """() => {
            const tb = document.querySelector('.topbar');
            const tr = document.querySelector('#transport');
            const vt = document.querySelector('#viewTabs');
            const th = document.querySelector('#btnTheme');
            const bbt = document.querySelector('#transport .field.pos-bbt');
            const clipped = [];
            tb.querySelectorAll('button').forEach(el => {
                const cs = getComputedStyle(el);
                if (cs.display === 'none' || cs.visibility === 'hidden') return;
                const r = el.getBoundingClientRect();
                if (r.width > 0 && el.scrollWidth > el.clientWidth + 2) clipped.push(el.id || el.textContent.trim());
                if (r.right > window.innerWidth + 1) clipped.push('OFF:' + (el.id || el.textContent.trim()));
            });
            return {
                topbarH: Math.round(tb.getBoundingClientRect().height),
                overflow: tb.scrollWidth > tb.clientWidth + 2,
                trTop: Math.round(tr.getBoundingClientRect().top),
                vtTop: Math.round(vt.getBoundingClientRect().top),
                themeOnBar: !!(th && th.getBoundingClientRect().width >= 16 && th.getBoundingClientRect().right <= window.innerWidth + 1),
                bbtVis: !!(bbt && getComputedStyle(bbt).display !== 'none' && bbt.getBoundingClientRect().width > 30),
                clipped,
            };
        }"""
        with sync_playwright() as p:
            for vw, vh, expect_single_row in ((1440, 900, True), (1280, 800, True), (1024, 768, False)):
                browser, page = self._open_page(p, vw, vh)
                try:
                    page.evaluate("() => { if (HX.emulator) HX.emulator.set('default', { silent: true }); if (HX.layoutMode) HX.layoutMode.set('simple'); HX.setView('arrange'); document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove()); }")
                    page.wait_for_timeout(350)
                    res = page.evaluate(js)
                    self.assertFalse(res["overflow"], f"{vw}x{vh} Simple topbar overflowed: {res}")
                    self.assertEqual(res["clipped"], [], f"{vw}x{vh} Simple topbar clipped buttons: {res}")
                    self.assertTrue(res["themeOnBar"], f"{vw}x{vh} #btnTheme must stay visible on Simple topbar: {res}")
                    self.assertTrue(res["bbtVis"], f"{vw}x{vh} Simple transport 1.1.1 LCD must remain visible: {res}")
                    if expect_single_row:
                        self.assertLessEqual(res["topbarH"], 54, f"{vw}x{vh} Simple topbar must be a compact single row: {res}")
                        self.assertLessEqual(abs(res["trTop"] - res["vtTop"]), 8, f"{vw}x{vh} #transport and #viewTabs must share one row: {res}")
                finally:
                    browser.close()

    def test_native_ui_wave49_to_54_craft_invariants(self) -> None:
        """Waves 49–54: dynamic Assistant mode chip, Groove Drummer vector SVG icon, left-aligned Theme Picker,
        sticky unclipped Piano Roll Hide button, non-overlapping Audio Clip tabs, and top-right tour offer."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_page(p, 1440, 900)
            try:
                page.evaluate("() => { if (HX.emulator) HX.emulator.set('default', { silent: true }); if (HX.layoutMode) HX.layoutMode.set('simple'); HX.setView('arrange'); }")
                page.wait_for_timeout(350)

                # 1. Dynamic Assistant mode chip flips when toggling Simple -> Advanced -> Simple
                chips_simple = page.evaluate("() => [...document.querySelectorAll('#assistant .chips button, #assistant .chip')].map(b => b.textContent.trim())")
                self.assertIn("Switch to Advanced mode", chips_simple, f"Expected Advanced chip in Simple mode: {chips_simple}")
                page.evaluate("() => { if (HX.layoutMode) HX.layoutMode.set('advanced'); }")
                page.wait_for_timeout(200)
                chips_adv = page.evaluate("() => [...document.querySelectorAll('#assistant .chips button, #assistant .chip')].map(b => b.textContent.trim())")
                self.assertIn("Switch to Simple mode", chips_adv, f"Expected Simple chip after switching to Advanced mode: {chips_adv}")

                # 2. Groove Drummer toolbar button renders crisp SVG (no drum emoji)
                gd = page.evaluate("""() => {
                    const b = document.getElementById('btnGrooveDrummer');
                    const svg = b && b.querySelector('svg');
                    const sr = svg && svg.getBoundingClientRect();
                    return { text: b ? b.textContent.trim() : '', hasSvg: !!svg, w: sr ? Math.round(sr.width) : 0, h: sr ? Math.round(sr.height) : 0 };
                }""")
                self.assertNotIn("🥁", gd["text"], f"Groove Drummer toolbar button should use vector SVG instead of emoji: {gd}")
                self.assertTrue(gd["hasSvg"] and gd["w"] >= 12 and gd["h"] >= 12, f"Groove Drummer SVG missing or collapsed: {gd}")

                # 3. Theme Picker labels sit immediately next to their swatches (left-aligned)
                page.evaluate("() => { const b = document.getElementById('btnTheme'); if (b) b.click(); }")
                page.wait_for_timeout(200)
                theme_gap = page.evaluate("""() => {
                    const opt = document.querySelector('#themePopover .theme-opt');
                    if (!opt) return null;
                    const kids = [...opt.children];
                    if (kids.length < 2) return null;
                    const r0 = kids[0].getBoundingClientRect(), r1 = kids[1].getBoundingClientRect();
                    return { gap: Math.round(r1.left - r0.right), jc: getComputedStyle(opt).justifyContent };
                }""")
                self.assertIsNotNone(theme_gap, "Theme popover option not found")
                self.assertLessEqual(theme_gap["gap"], 20, f"Theme Picker label drifted away from swatch: {theme_gap}")
                page.keyboard.press("Escape")
                page.wait_for_timeout(150)

                # 4. Piano Roll sticky Hide button is unclipped & inside .pr-lane-tabs
                page.evaluate("""() => {
                    const app = document.getElementById('app');
                    if (app && app.classList.contains('bottom-min')) { const b = document.getElementById('togDevices'); if (b) b.click(); }
                    HX.select('t6', 'c32');
                    const clipBtn = [...document.querySelectorAll('.dev-head button')].find(b => b.textContent.trim() === 'Clip');
                    if (clipBtn) clipBtn.click();
                }""")
                page.wait_for_timeout(350)
                pr = page.evaluate("""() => {
                    const bar = document.querySelector('.pr-lane-tabs');
                    const tog = document.querySelector('.pr-lane-tog');
                    if (!bar || !tog) return null;
                    const br = bar.getBoundingClientRect(), tr = tog.getBoundingClientRect();
                    return { sw: tog.scrollWidth, cw: tog.clientWidth, insideRight: tr.right <= br.right + 2 };
                }""")
                self.assertIsNotNone(pr, "Piano Roll lane bar not rendered")
                self.assertLessEqual(pr["sw"], pr["cw"] + 2, f"Piano Roll Hide button text clipped: {pr}")
                self.assertTrue(pr["insideRight"], f"Piano Roll Hide button spills past lane bar: {pr}")

                # 5. Audio Clip side tabs have zero horizontal overlap
                page.evaluate("() => { HX.select('t1', 'c1'); }")
                page.wait_for_timeout(300)
                clip_tabs = page.evaluate("""() => {
                    const tabs = [...document.querySelectorAll('.clip-side-tabs .clip-stab')];
                    const rects = tabs.map(t => ({ t: t.textContent.trim(), l: Math.round(t.getBoundingClientRect().left), r: Math.round(t.getBoundingClientRect().right) }));
                    let overlaps = 0;
                    for (let i = 1; i < rects.length; i++) {
                        if (rects[i].l < rects[i - 1].r - 1) overlaps++;
                    }
                    return { count: rects.length, overlaps, rects };
                }""")
                self.assertGreaterEqual(clip_tabs["count"], 4, f"Expected audio clip tabs: {clip_tabs}")
                self.assertEqual(clip_tabs["overlaps"], 0, f"Audio clip tabs overlap horizontally: {clip_tabs}")

                # 6. First-visit .tour-offer stays compact vertically and clear of #assistant, #browser, .topbar, .status across viewports
                for tv_w, tv_h in ((1440, 900), (1280, 800), (650, 800), (390, 844)):
                    ctx2 = browser.new_context(viewport={"width": tv_w, "height": tv_h})
                    try:
                        page2 = ctx2.new_page()
                        page2.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                        page2.wait_for_function("() => window.HX && HX.tour && HX.tour._core", timeout=15000)
                        page2.evaluate("() => { if (!document.querySelector('.tour-offer') && HX.tour._core.showOffer) HX.tour._core.showOffer(); }")
                        page2.wait_for_selector(".tour-offer", timeout=5000)
                        page2.wait_for_timeout(200)
                        tour_m = page2.evaluate("""() => {
                            const offer = document.querySelector('.tour-offer');
                            if (!offer) return null;
                            const o = offer.getBoundingClientRect();
                            const hit = (sel) => {
                                const e = document.querySelector(sel);
                                if (!e) return false;
                                const cs = getComputedStyle(e);
                                if (cs.display === 'none' || cs.visibility === 'hidden') return false;
                                const r = e.getBoundingClientRect();
                                if (r.width < 1 || r.height < 1) return false;
                                return o.left < r.right - 1 && o.right > r.left + 1 && o.top < r.bottom - 1 && o.bottom > r.top + 1;
                            };
                            return {
                                h: Math.round(o.height),
                                overlapsAssistant: hit('#assistant'),
                                overlapsBrowser: hit('#browser'),
                                overlapsTopbar: hit('.topbar'),
                                overlapsStatus: hit('.status'),
                            };
                        }""")
                    finally:
                        ctx2.close()
                    self.assertIsNotNone(tour_m, f"{tv_w}x{tv_h}: .tour-offer must be mountable")
                    self.assertLessEqual(tour_m["h"], 240, f"{tv_w}x{tv_h}: .tour-offer stretched vertically: {tour_m}")
                    self.assertFalse(tour_m["overlapsAssistant"], f"{tv_w}x{tv_h}: .tour-offer overlaps #assistant: {tour_m}")
                    self.assertFalse(tour_m["overlapsBrowser"], f"{tv_w}x{tv_h}: .tour-offer overlaps #browser: {tour_m}")
                    self.assertFalse(tour_m["overlapsTopbar"], f"{tv_w}x{tv_h}: .tour-offer overlaps .topbar: {tour_m}")
                    self.assertFalse(tour_m["overlapsStatus"], f"{tv_w}x{tv_h}: .tour-offer overlaps .status: {tour_m}")
            finally:
                browser.close()

    # ── Safari 15.6 (macOS 12): fallback lines must apply on a browser without color-mix() ──
    _PAINT_SNAPSHOT_JS = r"""() => {
        const out = {};
        const vis = (el) => {
            const r = el.getBoundingClientRect();
            if (r.width < 1 || r.height < 1) return false;
            for (let n = el; n && n !== document.body; n = n.parentElement) {
                const cs = getComputedStyle(n);
                if (cs.display === 'none' || cs.visibility === 'hidden') return false;
            }
            return true;
        };
        for (const el of document.querySelectorAll('body *')) {
            if (!vis(el)) continue;
            const cls = String(el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className).trim().split(/\s+/).slice(0, 3).join('.');
            const k = el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + '.' + cls;
            if (out[k]) continue;
            const cs = getComputedStyle(el);
            const clear = cs.backgroundColor === 'transparent' || /,\s*0\)$|\/\s*0\)$/.test(cs.backgroundColor);
            out[k] = { bg: !clear, border: parseFloat(cs.borderTopWidth) > 0 && cs.borderTopStyle !== 'none' };
        }
        return out;
    }"""

    def test_wave2_lane1_builder_minimize_solo_outline_modals_and_zoom_sync(self) -> None:
        """Chromium and WebKit on the page itself (the demo song):
        the element builder reads a space as a dot; the Assistant's minimize button hides it docked, floating and
        with the small pop-up placement (.ai-float) on at load; a group's "solo inside" outline comes from the
        stylesheet; an open Remote Support / Chord Track dialog blocks page shortcuts; a size change made in one
        window reaches another window without being cleared by the old size key."""
        from playwright.sync_api import sync_playwright

        seed = "try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}"
        assistant_js = """() => {
            const el = document.getElementById('assistant');
            const cs = getComputedStyle(el), r = el.getBoundingClientRect();
            return { display: cs.display, w: Math.round(r.width), h: Math.round(r.height), cls: document.getElementById('app').className };
        }"""
        with sync_playwright() as p:
            launched = []
            for eng_name in ("chromium", "webkit"):
                try:
                    browser = getattr(p, eng_name).launch(headless=True)
                except Exception:
                    if eng_name == "chromium":
                        raise
                    continue   # WebKit is optional on a machine without it
                launched.append(eng_name)
                try:
                    # 1. minimize, in each window mode the Assistant can start in
                    for mode in ("docked", "floating", "ai-float"):
                        where = f"{eng_name} {mode}"
                        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                        page = ctx.new_page()
                        extra = ""
                        if mode == "floating":
                            extra = "try { localStorage.setItem('hx.pref.asFloating', 'true'); } catch (e) {}"
                        elif mode == "ai-float":
                            extra = "document.addEventListener('DOMContentLoaded', () => document.getElementById('app').classList.add('ai-float'));"
                        page.add_init_script(seed + extra)
                        page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                        page.wait_for_function("() => window.HX && HX.toggleDock && document.getElementById('asMinBtn')", timeout=15000)
                        page.wait_for_timeout(700)
                        page.evaluate("() => document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove())")
                        before = page.evaluate(assistant_js)
                        self.assertEqual(before["display"], "flex", f"{where}: the Assistant should start shown: {before}")
                        self.assertGreater(before["w"] * before["h"], 10000, f"{where}: {before}")
                        if mode == "floating":
                            self.assertIn("as-floating", before["cls"].split(), where)
                        if mode == "ai-float":
                            self.assertIn("ai-float", before["cls"].split(), where)
                        page.locator("#asMinBtn").click(timeout=5000)      # a real click: fails if something covers the button
                        page.wait_for_timeout(250)
                        after = page.evaluate(assistant_js)
                        self.assertEqual(after["display"], "none", f"{where}: the minimize button left the Assistant on screen: {after}")
                        self.assertEqual((after["w"], after["h"]), (0, 0), where)
                        self.assertIn("dock-min", after["cls"].split(), where)
                        self.assertNotIn("ai-float", after["cls"].split(), f"{where}: minimizing must end the pop-up placement")
                        # and it comes back
                        page.evaluate("() => HX.toggleDock()")
                        page.wait_for_timeout(250)
                        back = page.evaluate(assistant_js)
                        self.assertEqual(back["display"], "flex", f"{where}: the Assistant did not come back: {back}")
                        self.assertGreater(back["w"] * back["h"], 10000, f"{where}: {back}")
                        if mode == "floating":
                            self.assertIn("as-floating", back["cls"].split(), f"{where}: a floating window should come back floating")
                        ctx.close()

                    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                    page = ctx.new_page()
                    page.add_init_script(seed)
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && HX.setUiZoomPct && HX.modalOpen && document.getElementById('assistant')", timeout=15000)
                    page.wait_for_timeout(400)

                    # 2. the element builder: a space where a dot was meant still gives the element and its classes
                    built = page.evaluate("""() => {
                        const a = HX.h('button.btn.primary noeng-hero-btn', { type: 'button' }, 'x');
                        const b = HX.h('button.btn.primary.noeng-hero-btn', { type: 'button' }, 'x');
                        const c = HX.h('span.one  two#three');
                        return { a: [a.tagName, Array.from(a.classList)], b: [b.tagName, Array.from(b.classList)], c: [c.tagName, Array.from(c.classList), c.id] };
                    }""")
                    self.assertEqual(built["a"], ["BUTTON", ["btn", "primary", "noeng-hero-btn"]], eng_name)
                    self.assertEqual(built["a"], built["b"], eng_name)
                    self.assertEqual(built["c"], ["SPAN", ["one", "two"], "three"], eng_name)

                    # 3. "a track inside this group is soloed": outlined by the stylesheet, in both themes
                    for theme in ("dark", "light"):
                        solo = page.evaluate("""(theme) => {
                            if (theme === 'light') document.documentElement.dataset.theme = 'light'; else delete document.documentElement.dataset.theme;
                            const row = document.createElement('div');
                            row.style.cssText = 'position:fixed;left:300px;top:300px';
                            const plain = HX.h('button.tog.s', { type: 'button' }, 'S');
                            const inside = HX.h('button.tog.s.solo-inside', { type: 'button' }, 'S');
                            const on = HX.h('button.tog.s.on.solo-inside', { type: 'button' }, 'S');
                            row.append(plain, inside, on); document.body.append(row);
                            const g = (el) => { const cs = getComputedStyle(el); return { shadow: cs.boxShadow, color: cs.color, bg: cs.backgroundColor }; };
                            const out = { plain: g(plain), inside: g(inside), on: g(on) };
                            row.remove();
                            delete document.documentElement.dataset.theme;
                            return out;
                        }""", theme)
                        where = f"{eng_name} {theme}"
                        self.assertIn("inset", solo["inside"]["shadow"], f"{where}: no outline on a group with a soloed track inside: {solo}")
                        self.assertNotEqual(solo["inside"]["color"], solo["plain"]["color"], f"{where}: {solo}")
                        self.assertEqual(solo["inside"]["bg"], solo["plain"]["bg"], f"{where}: the outline must not fill the button like Solo on")
                        self.assertNotIn("inset", solo["on"]["shadow"], f"{where}: a group whose own Solo is on keeps the filled look only")

                    # 4. dialogs that must block the page's shortcuts
                    modal = page.evaluate("""() => {
                        const out = { idle: HX.modalOpen() };
                        for (const sel of ['div.overlay.hx-open-ov', 'div.ct-dlg-back', 'div.ct-pop']) {
                            const el = HX.h(sel); document.body.append(el);
                            out[sel] = [HX.modalOpen(), HX.onlyChordPickerOpen()];
                            el.hidden = true;
                            out[sel + ' hidden'] = HX.modalOpen();
                            el.remove();
                        }
                        out.after = HX.modalOpen();
                        return out;
                    }""")
                    self.assertEqual(modal["idle"], False, f"{eng_name}: {modal}")
                    self.assertEqual(modal["div.overlay.hx-open-ov"], [True, False], f"{eng_name}: {modal}")
                    self.assertEqual(modal["div.ct-dlg-back"], [True, False], f"{eng_name}: {modal}")
                    self.assertEqual(modal["div.ct-pop"], [True, True], f"{eng_name}: {modal}")
                    for sel in ("div.overlay.hx-open-ov", "div.ct-dlg-back", "div.ct-pop"):
                        self.assertEqual(modal[sel + " hidden"], False, f"{eng_name}: a hidden {sel} must not block the keys")
                    self.assertEqual(modal["after"], False, f"{eng_name}: {modal}")

                    # 5. two windows: a size set in one arrives in the other and is not cleared by the old size key
                    other = ctx.new_page()
                    other.add_init_script(seed)
                    other.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    other.wait_for_function("() => window.HX && HX.setUiZoomPct && HX.setScale", timeout=15000)
                    read = """() => ({ scale: document.documentElement.style.getPropertyValue('--ui-scale').trim(),
                                       computed: parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--ui-scale')),
                                       zoom: document.documentElement.dataset.uiZoom, named: document.documentElement.dataset.scale })"""
                    # the old key is present, as in a profile saved by an early version; then the size changes
                    other.evaluate("() => { localStorage.setItem('hx_ui_zoom', '1.2'); }")
                    page.wait_for_timeout(250)
                    other.evaluate("() => HX.setUiZoomPct(120)")       # writes hx.uiZoom=120 and removes hx_ui_zoom
                    page.wait_for_function("() => document.documentElement.dataset.uiZoom === '120'", timeout=4000)
                    page.wait_for_timeout(300)                          # every storage message has arrived
                    got = page.evaluate(read)
                    self.assertEqual(got["scale"], "1.8", f"{eng_name}: removing the old size key cleared the size set by the other window: {got}")
                    self.assertAlmostEqual(got["computed"], 1.8, places=3, msg=f"{eng_name}: {got}")
                    # a named size chosen in the other window is taken too (it was read as 100% before)
                    other.evaluate("() => HX.setScale('large')")
                    page.wait_for_function("() => document.documentElement.dataset.scale === 'large'", timeout=4000)
                    page.wait_for_timeout(300)
                    got = page.evaluate(read)
                    self.assertEqual((got["named"], got["scale"]), ("large", ""), f"{eng_name}: {got}")
                    self.assertAlmostEqual(got["computed"], 1.3, places=3, msg=f"{eng_name}: {got}")
                    self.assertEqual(got["zoom"], "87", f"{eng_name}: {got}")
                    other.evaluate("() => HX.setUiZoomPct(100)")
                    page.wait_for_function("() => document.documentElement.dataset.uiZoom === '100'", timeout=4000)
                    page.wait_for_timeout(300)
                    got = page.evaluate(read)
                    self.assertAlmostEqual(got["computed"], 1.5, places=3, msg=f"{eng_name}: {got}")
                    ctx.close()
                finally:
                    browser.close()
            self.assertIn("chromium", launched)

    def test_fallback_lines_apply_on_a_browser_without_color_mix(self) -> None:
        """Serve the page with color-mix() renamed to a function no browser knows: exactly what Safari 15.6 sees.
        Without the head shim, every declaration that mixes var() into it wins over its fallback and then fails
        (measured: 109 kinds of visible element lost their background and 40 their border). With it, none may."""
        from playwright.sync_api import sync_playwright

        unknown = b"color-nomix("

        class _NoColorMix(http.server.SimpleHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                path = Path(self.translate_path(self.path.split("?")[0]))
                if path.suffix in (".css", ".js", ".html") and path.is_file():
                    data = path.read_bytes().replace(b"color-mix(", unknown)
                    ctype = {".css": "text/css", ".js": "application/javascript", ".html": "text/html"}[path.suffix]
                    self.send_response(200)
                    self.send_header("Content-Type", ctype + "; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                super().do_GET()

        sim = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_NoColorMix, directory=str(DAW_DIR)))
        threading.Thread(target=sim.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                launched = []
                for eng_name in ("chromium", "webkit"):
                    try:
                        browser = getattr(p, eng_name).launch(headless=True)
                    except Exception:
                        if eng_name == "chromium":
                            raise
                        continue   # WebKit is optional on a machine without it
                    launched.append(eng_name)
                    try:
                        snaps = {}
                        for kind, port in (("real", self.port), ("sim", sim.server_address[1])):
                            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                            page = ctx.new_page()
                            page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
                            page.goto(f"http://127.0.0.1:{port}/index.html", wait_until="load", timeout=20000)
                            page.wait_for_function("() => window.HX && HX.emulator && HX.renderDevices", timeout=15000)
                            snaps[kind] = {}
                            for view in ("arrange", "mixer"):
                                page.evaluate("(v) => { if (HX.layoutMode) HX.layoutMode.set('advanced'); HX.setView(v); document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove()); }", view)
                                page.wait_for_timeout(450)
                                snaps[kind][view] = page.evaluate(self._PAINT_SNAPSHOT_JS)
                            if kind == "sim":
                                state = page.evaluate(
                                    """(fn) => {
                                        const left = [];
                                        const walk = (rules, from) => {
                                            for (const r of rules) {
                                                if (r.cssRules && r.cssRules.length) walk(r.cssRules, from);
                                                else if (r.style && r.cssText.indexOf(fn) >= 0) left.push(from + ': ' + r.cssText.slice(0, 90));
                                            }
                                        };
                                        for (const sh of document.styleSheets) {
                                            if (sh.disabled) continue;
                                            let rules = null;
                                            try { rules = sh.cssRules; } catch (e) { continue; }
                                            walk(rules, (sh.ownerNode && (sh.ownerNode.getAttribute('data-hx-from') || sh.ownerNode.getAttribute('href') || sh.ownerNode.id)) || 'style');
                                        }
                                        return { flag: document.documentElement.getAttribute('data-no-color-mix'), left, replaced: document.querySelectorAll('style[data-hx-from]').length };
                                    }""",
                                    unknown.decode(),
                                )
                                self.assertEqual(state["flag"], "1", f"{eng_name}: the shim must switch on when the function is unknown")
                                self.assertGreater(state["replaced"], 5, f"{eng_name}: stylesheets re-read without the unknown function: {state}")
                                self.assertEqual(state["left"], [], f"{eng_name}: rules still carry the unknown function")
                            else:
                                self.assertIsNone(page.evaluate("() => document.documentElement.getAttribute('data-no-color-mix')"), f"{eng_name}: a browser with color-mix() must not run the shim")
                            ctx.close()
                        lost = []
                        compared = 0
                        for view, real in snaps["real"].items():
                            for key, was in real.items():
                                now = snaps["sim"][view].get(key)
                                if not now:
                                    continue
                                compared += 1
                                if was["bg"] and not now["bg"]:
                                    lost.append(f"{view}: {key} lost its background")
                                if was["border"] and not now["border"]:
                                    lost.append(f"{view}: {key} lost its border")
                        self.assertGreater(compared, 300, f"{eng_name}: too few elements compared")
                        self.assertEqual(lost, [], f"{eng_name}: {len(lost)} elements fall to nothing without color-mix():\n  " + "\n  ".join(lost[:25]))
                    finally:
                        browser.close()
                self.assertIn("chromium", launched)
        finally:
            sim.shutdown()
            sim.server_close()


if __name__ == "__main__":
    unittest.main()
