"""Cross-engine (Chromium + WebKit), multi-viewport, multi-theme, multi-layout, multi-zoom UI geometry gate.

Prevents regressions like:
  - Browser sticky/footer rows (e.g. Scan DAW Projects…) overlapping category rows (MIDI Effects, Drums, etc.)
  - Unstyled/half-width browser action buttons (e.g. Missing Files…)
  - Device cards (e.g. Hypnomix Limiter with visualizer + knobs + Gain Reduction readout) crushing .params or clipping .outs
  - Squished .dev-add ("Add a plug-in") targets
  - Clipped topbar/appbar/status-bar buttons or collapsed 0x0 SVGs across devices, OS engines, themes, layouts, and zooms
  - Top bar, app bar or layout control bar buttons pushed off the right edge, laid over each other, or not clickable
    (document.elementFromPoint) in any view (Arrange, Session, Mixer, Review, DJ, Looper, Remix), any of the 7 layouts,
    any named size (Compact, Comfortable, Large, Extra Large), Simple or Advanced mode, at 1024x768, 1280x800 and 1440x900
  - Button text cut off anywhere on the page in those same states
  - Any of that in the four desktop window sizes (1024x768, 1280x800, 1440x900, 1920x1080) x all 7 views x Simple and
    Advanced x the four themes (Dark, Light, Paper, Session-Classic), or in any of the 7 layouts in a 1920x1080 window;
    a theme, mode or window size that was asked for and did not take effect; two themes that look the same
  - A DAW layout's HypnoDAW app bar repeating a control the layout's own control bar already has (Ableton's
    Arrangement/Session, Logic/REAPER Mixer, FL Playlist/Rack/Mixer, Save/Export already in File), any view or core
    HypnoDAW button (Settings, File, Edit, Layout, Tools, Help, Scan, Theme, Zoom, Assistant) not reachable, or the bar
    wrapping onto a second row

Controlled via env vars:
  - HX_UI_ENGINES: comma-separated Playwright engines to run (default: "chromium,webkit" if webkit is installed, else "chromium";
    in CI with HX_BROWSER_JOB=1, every requested engine MUST launch and never silently skip).
"""
from __future__ import annotations

import functools
import http.server
import os
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"

EMULATORS = ("default", "ableton", "logic", "pt", "gb", "fl", "reaper")
THEMES = ("dark", "light")
VIEWPORTS = (
    (1280, 800),   # 13" MacBook Air / compact laptop
    (1440, 900),   # 13-14" MacBook Pro / standard laptop
    (1920, 1080),  # 1080p desktop / Windows monitor
)
ZOOM_SCALES = (0.85, 1.0, 1.15, 1.25)

# Every view x layout x named size (HX.setScale) x mode: the chrome matrix below.
VIEWS = ("arrange", "session", "mixer", "review", "dj", "looper", "remix")
NAMED_SCALES = ("compact", "comfortable", "large", "xlarge")
CHROME_VIEWPORTS = (
    (1024, 768),   # small laptop / the narrowest supported desktop window
    (1280, 800),
    (1440, 900),
)
GB_VIEWS = ("arrange", "review", "dj", "looper", "remix")   # GB-style has no Session or Mixer view
# The four desktop window sizes x every view x Simple and Advanced x every theme (the desktop matrix below)
DESKTOP_VIEWPORTS = CHROME_VIEWPORTS + ((1920, 1080),)
ALL_THEMES = ("dark", "light", "paper", "session-classic")
LAYOUT_MODES = ("simple", "advanced")
# The view switches each layout's own control bar already has; the HypnoDAW app bar above it must not repeat them
OWN_VIEW_SWITCHES = {
    "ableton": {"arrange": "#btnAblArrange", "session": "#btnAblSession"},
    "logic": {"mixer": "#btnLogicMixer"},
    "pt": {},
    "gb": {},
    "fl": {"arrange": "#btnFlPlaylist", "session": "#btnFlRack", "mixer": "#btnFlMixer"},
    "reaper": {"mixer": "#btnRprMixer"},
}
APPBAR_CORE_IDS = (
    "btnSettings", "btnFileMenu", "btnEditMenu", "btnEmulatorMenu", "btnToolsMenu", "btnHelpMenu",
    "emuBtnScan", "emuBtnTheme", "emuBtnZoom", "btnAssistantMenu",
)


def _playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


def _requested_engines() -> list[str]:
    env = os.environ.get("HX_UI_ENGINES", "").strip()
    if env:
        return [e.strip().lower() for e in env.split(",") if e.strip()]
    # Default: run WebKit too on macOS (matches WKWebView) when installed, plus Chromium everywhere
    return ["chromium", "webkit"] if sys.platform == "darwin" else ["chromium"]


@unittest.skipUnless(
    _playwright_available() or os.environ.get("HX_BROWSER_JOB") == "1",
    "playwright not installed in this Python environment",
)
class DawUiFullMatrixBrowserChecks(unittest.TestCase):
    """Real-browser geometry matrix across engines, viewports, themes, layouts, and zoom scales."""

    @classmethod
    def setUpClass(cls) -> None:
        class _Quiet(http.server.SimpleHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

        handler = functools.partial(_Quiet, directory=str(DAW_DIR))
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "httpd", None):
            cls.httpd.shutdown()
            cls.httpd.server_close()

    def _audit_page(self, page, label: str) -> list[dict]:
        return page.evaluate(
            """([label, OWN_VIEW_SWITCHES]) => {
                const vis = el => {
                    if (!el || el.hidden) return false;
                    const cs = getComputedStyle(el);
                    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0.5 && r.height > 0.5;
                };
                const issues = [];

                // 1. Browser sidebar: zero overlapping .br-cat rows and full-width action buttons
                const brCats = document.querySelector('#browser .br-cats');
                if (brCats && vis(brCats)) {
                    const brRect = brCats.getBoundingClientRect();
                    const rows = Array.from(brCats.querySelectorAll(':scope > .br-cat')).filter(vis);
                    for (let i = 0; i < rows.length; i++) {
                        const a = rows[i].getBoundingClientRect();
                        for (let j = i + 1; j < rows.length; j++) {
                            const b = rows[j].getBoundingClientRect();
                            const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
                            const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
                            if (ox > 2 && oy > 2) {
                                issues.push({
                                    label, kind: 'browser_row_overlap',
                                    a: (rows[i].textContent || '').trim().slice(0, 28),
                                    b: (rows[j].textContent || '').trim().slice(0, 28),
                                    oy: Math.round(oy),
                                });
                            }
                        }
                    }
                    for (const sel of ['.br-scan-daws', '.br-missing-btn']) {
                        const btn = document.querySelector('#browser ' + sel);
                        if (btn && vis(btn)) {
                            const br = btn.getBoundingClientRect();
                            if (brRect.width > 80 && br.width < brRect.width * 0.85) {
                                issues.push({ label, kind: 'browser_btn_narrow', sel, w: Math.round(br.width), containerW: Math.round(brRect.width) });
                            }
                            if (sel === '.br-scan-daws' && br.top < brRect.bottom - 1.5) {
                                issues.push({ label, kind: 'scan_overlaps_br_cats', scanTop: Math.round(br.top), catsBottom: Math.round(brRect.bottom) });
                            }
                        }
                    }
                }

                // 2. Device rack: zero crushed .params or clipped .outs on Limiter/visualizer cards
                const devicesEl = document.getElementById('devices');
                if (devicesEl && vis(devicesEl)) {
                    const density = devicesEl.getAttribute('data-density') || 'normal';
                    for (const dev of Array.from(devicesEl.querySelectorAll('.dev')).filter(vis)) {
                        const title = (dev.querySelector('.dev-t b')?.textContent || 'device').trim();
                        const params = dev.querySelector('.params');
                        if (params && vis(params) && params.scrollWidth > params.clientWidth + 4) {
                            issues.push({
                                label, kind: 'device_params_clipped', title,
                                sw: params.scrollWidth, cw: params.clientWidth,
                            });
                        }
                        const outs = dev.querySelector('.outs');
                        if (outs && vis(outs) && outs.scrollWidth > outs.clientWidth + 4) {
                            issues.push({
                                label, kind: 'device_outs_clipped', title,
                                sw: outs.scrollWidth, cw: outs.clientWidth,
                            });
                        }
                    }
                    const devAdd = devicesEl.querySelector('.dev-add:not(.hx-empty)');
                    if (devAdd && vis(devAdd)) {
                        const minW = density === 'skinny' ? 92 : 120;
                        const w = Math.round(devAdd.getBoundingClientRect().width);
                        if (w < minW) {
                            issues.push({ label, kind: 'dev_add_too_narrow', density, w, minW });
                        }
                    }
                }

                // 3. Topbar/Appbar/Status bar: stay within viewport vertically and zero 0x0 SVGs inside visible buttons
                const vh = window.innerHeight;
                const vw = window.innerWidth;
                const curEmu = document.documentElement.getAttribute('data-emulator') || 'default';
                for (const sel of ['.appbar', '#panelToggles']) {
                    const bar = document.querySelector(sel);
                    if (bar && vis(bar)) {
                        const r = bar.getBoundingClientRect();
                        if (r.top < -2 || r.bottom > vh + 2) {
                            issues.push({ label, kind: 'bar_offscreen_y', sel, top: Math.round(r.top), bottom: Math.round(r.bottom), vh });
                        }
                        for (const btn of Array.from(bar.querySelectorAll('button')).filter(vis)) {
                            for (const svg of btn.querySelectorAll('svg')) {
                                const sr = svg.getBoundingClientRect();
                                if (sr.width < 8 || sr.height < 8) {
                                    issues.push({ label, kind: 'zero_svg', sel, btn: btn.id || btn.className, w: Math.round(sr.width), h: Math.round(sr.height) });
                                }
                            }
                        }
                    }
                }

                // 4. All non-default layout options show one unified HypnoDAW .appbar: every view reachable exactly once
                //    (a HypnoDAW tab or the layout's own control bar switch, never both) and the core HypnoDAW buttons on it
                if (curEmu !== 'default') {
                    const emuTabs = document.getElementById('emuViewTabs');
                    const emuBtns = document.getElementById('emuQuickBtns');
                    const own = (OWN_VIEW_SWITCHES[curEmu] || {});
                    if (!emuTabs || !vis(emuTabs)) {
                        issues.push({ label, kind: 'missing_emu_view_tabs', curEmu });
                    } else {
                        const requiredViews = curEmu === 'gb' ? ['arrange', 'review', 'dj', 'looper', 'remix'] : ['arrange', 'session', 'mixer', 'review', 'dj', 'looper', 'remix'];
                        for (const v of requiredViews) {
                            const b = emuTabs.querySelector(`button[data-view="${v}"]`);
                            const ownBtn = own[v] ? document.querySelector(own[v]) : null;
                            const controls = [b, ownBtn].filter((x) => x && vis(x));
                            if (controls.length === 0) issues.push({ label, kind: 'emu_view_unreachable', curEmu, view: v });
                            if (controls.length > 1) issues.push({ label, kind: 'emu_view_duplicated', curEmu, view: v });
                            for (const c of controls) {
                                const br = c.getBoundingClientRect();
                                if (br.right > vw + 2 || br.left < -2) issues.push({ label, kind: 'emu_view_control_offscreen', curEmu, view: v, right: Math.round(br.right), vw });
                                if (c.scrollWidth > c.clientWidth + 2) issues.push({ label, kind: 'emu_view_control_clipped', curEmu, view: v, sw: c.scrollWidth, cw: c.clientWidth });
                            }
                        }
                    }
                    if (!emuBtns || !vis(emuBtns)) {
                        issues.push({ label, kind: 'missing_emu_quick_btns', curEmu });
                    }
                    for (const id of ['emuBtnScan', 'emuBtnTheme', 'emuBtnZoom', 'btnSettings', 'btnFileMenu', 'btnEditMenu', 'btnEmulatorMenu', 'btnToolsMenu', 'btnHelpMenu', 'btnAssistantMenu']) {
                        const b = document.getElementById(id);
                        if (!b || !vis(b) || b.closest('.hx-more-pop')) {
                            issues.push({ label, kind: 'missing_appbar_btn', curEmu, id });
                        } else {
                            const br = b.getBoundingClientRect();
                            if (br.right > vw + 2) issues.push({ label, kind: 'appbar_btn_offscreen', curEmu, id, right: Math.round(br.right), vw });
                            if (b.scrollWidth > b.clientWidth + 2) issues.push({ label, kind: 'appbar_btn_clipped', curEmu, id, sw: b.scrollWidth, cw: b.clientWidth });
                        }
                    }
                }

                return issues;
            }""",
            [label, OWN_VIEW_SWITCHES],
        )

    def test_ui_geometry_matrix_engines_layouts_themes_viewports_and_zooms(self) -> None:
        from playwright.sync_api import sync_playwright

        engines = _requested_engines()
        strict = os.environ.get("HX_BROWSER_JOB") == "1"
        all_issues: list[dict] = []
        ran_engines: list[str] = []

        with sync_playwright() as p:
            for eng_name in engines:
                launcher = getattr(p, eng_name, None)
                if launcher is None:
                    self.fail(f"Unknown Playwright engine: {eng_name}")
                try:
                    browser = launcher.launch(headless=True)
                except Exception as exc:
                    if strict or eng_name == "chromium":
                        raise
                    print(f"[matrix] skipping unavailable local engine {eng_name}: {exc}")
                    continue
                ran_engines.append(eng_name)
                try:
                    # A. All 7 layouts x both themes across 1280x800 and 1440x900
                    for vw, vh in VIEWPORTS:
                        ctx = browser.new_context(viewport={"width": vw, "height": vh})
                        page = ctx.new_page()
                        page_errors: list[str] = []
                        page.on("pageerror", lambda err: page_errors.append(str(err)))
                        page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                        page.wait_for_function("() => window.HX && HX.emulator && HX.renderDevices", timeout=15000)
                        page.evaluate("""() => {
                            localStorage.setItem('hx.tourPrompted', '1');
                            localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));
                            document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove());
                            if (HX.layoutMode) HX.layoutMode.set('advanced');
                            const t = HX.S && HX.S.session && HX.S.session.tracks && HX.S.session.tracks[0];
                            if (t) {
                                t.devices = [{
                                    id: 'lim_matrix', name: 'Hypnomix Limiter', kind: 'comp', on: true,
                                    params: [
                                        { n: 'Gain', v: 0.0, min: -12, max: 24, unit: 'dB', def: 0 },
                                        { n: 'Ceiling', v: -0.3, min: -12, max: 0, unit: 'dB', def: -0.3 },
                                        { n: 'Release', v: 60, min: 10, max: 500, unit: 'ms', def: 60 },
                                    ],
                                    outs: [{ n: 'Gain Reduction (dB)', v: 0.0, unit: '' }],
                                }];
                                if (HX.selectTrack) HX.selectTrack(t.id);
                            }
                        }""")

                        # On 1920x1080 check key layouts; on laptop viewports check all 7 layouts
                        emus = EMULATORS if vw <= 1440 else ("default", "ableton", "logic")
                        themes = THEMES if vw == 1280 else ("dark",)
                        for theme in themes:
                            page.evaluate(f"() => {{ if (HX.theme && HX.theme.set) HX.theme.set('{theme}'); else document.documentElement.setAttribute('data-theme', '{theme}'); }}")
                            for emu in emus:
                                page.evaluate(f"() => {{ HX.emulator.set('{emu}', {{ silent: true }}); if (HX.setView) HX.setView('arrange'); if (HX.renderDevices) HX.renderDevices(); }}")
                                page.wait_for_timeout(80)
                                label = f"{eng_name}|{vw}x{vh}|{theme}|{emu}|zoom=1.0"
                                all_issues.extend(self._audit_page(page, label))

                        # B. Multi-zoom check on 1280x800 (default + ableton layouts)
                        if vw == 1280:
                            for emu in ("default", "ableton"):
                                page.evaluate(f"() => {{ HX.emulator.set('{emu}', {{ silent: true }}); if (HX.setView) HX.setView('arrange'); }}")
                                for scale in ZOOM_SCALES:
                                    page.evaluate(
                                        f"() => {{ document.documentElement.style.setProperty('--ui-scale', '{scale}'); document.documentElement.style.setProperty('--chrome-scale', '{scale}'); if (HX.reflowToolbars) HX.reflowToolbars(); if (HX.renderDevices) HX.renderDevices(); }}"
                                    )
                                    page.wait_for_timeout(60)
                                    label = f"{eng_name}|{vw}x{vh}|dark|{emu}|zoom={scale}"
                                    all_issues.extend(self._audit_page(page, label))
                            page.evaluate("() => { document.documentElement.style.removeProperty('--ui-scale'); document.documentElement.style.removeProperty('--chrome-scale'); }")

                        if page_errors:
                            all_issues.append({"label": f"{eng_name}|{vw}x{vh}", "kind": "pageerror", "errors": page_errors[:5]})
                        ctx.close()
                finally:
                    browser.close()

        self.assertTrue(ran_engines, "No Playwright browser engine ran")
        self.assertEqual(
            all_issues,
            [],
            f"UI geometry matrix defects ({len(all_issues)} across {ran_engines}):\n" + "\n".join(str(x) for x in all_issues[:20]),
        )

    # ── Chrome matrix: every view x layout x named size x mode x viewport, both engines ──
    _CHROME_AUDIT_JS = r"""async ([emu, mode, scale, view, theme, label, OWN, CORE]) => {
        HX.emulator.set(emu, { silent: true });
        if (HX.layoutMode) HX.layoutMode.set(mode);
        // Review has two layouts of its own: the guided one is measured with Simple, the Advanced one with Advanced
        HX.guidedReview.setLayout(mode === 'advanced' ? 'advanced' : 'guided', { localOnly: true });
        if (HX.setTheme) HX.setTheme(theme);
        HX.setScale(scale);
        HX.setView(view);
        if (HX.reflowToolbars) HX.reflowToolbars();
        document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove());
        // two frames: the bars' ResizeObserver reflow lands on the next frame
        await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
        if (HX.reflowToolbars) HX.reflowToolbars();
        await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));

        const vw = innerWidth, vh = innerHeight;
        const visChain = (el) => {
            for (let n = el; n && n !== document.body; n = n.parentElement) {
                const cs = getComputedStyle(n);
                if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden || parseFloat(cs.opacity) === 0) return false;
                if (n.getAttribute && n.getAttribute('aria-hidden') === 'true') return false;
            }
            return true;
        };
        const closed = (el) => !!el.closest('.top-pop:not(.open), .pop:not(.open), [role="menu"]:not(.open), dialog:not([open]), .modal:not(.open)');
        const name = (el) => {
            if (el.id) return '#' + el.id;
            const cls = String(el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className || '').trim().split(/\s+/).filter(Boolean).slice(0, 3).join('.');
            let anc = '';
            for (let p = el.parentElement, i = 0; p && i < 6; i++, p = p.parentElement) { if (p.id) { anc = '#' + p.id + ' '; break; } }
            return anc + el.tagName.toLowerCase() + (cls ? '.' + cls : '');
        };
        const issues = [];
        const add = (kind, what, extra) => issues.push(Object.assign({ label, kind, what }, extra || {}));

        // 1. every visible button on the page: real text clipping and collapsed icons
        let scanned = 0;
        for (const b of document.querySelectorAll('button, [role="tab"]')) {
            if (closed(b) || !visChain(b)) continue;
            const r = b.getBoundingClientRect();
            if (r.width < 0.5 || r.height < 0.5 || r.right <= 0 || r.bottom <= 0 || r.left >= vw || r.top >= vh) continue;
            const txt = (b.textContent || '').trim();
            if (txt) scanned++;
            if (txt && b.scrollWidth > b.clientWidth + 2) {
                // scrollWidth also counts the invisible hit-target overlay of a small toggle (hit_targets.css ::after),
                // so confirm with the laid-out content itself: it must leave the button's own box to count as cut off
                const rg = document.createRange();
                rg.selectNodeContents(b);
                const tr = rg.getBoundingClientRect();
                const il = r.left + b.clientLeft, ir = il + b.clientWidth;
                const spill = Math.max(tr.right - ir, il - tr.left);
                if (spill > 1.5) add('button_text_clipped', name(b) + ' "' + txt.slice(0, 20) + '"', { sw: b.scrollWidth, cw: b.clientWidth, spill: Math.round(spill * 10) / 10 });
            }
            for (const svg of b.querySelectorAll('svg')) {
                if (!visChain(svg)) continue;
                const sr = svg.getBoundingClientRect();
                if (sr.width < 4 || sr.height < 4) add('zero_svg', name(b), { w: Math.round(sr.width), h: Math.round(sr.height) });
            }
        }

        // 2. the bars at the top and bottom of the window: on screen, not on top of each other, clickable
        const seen = new Set();
        const barBtns = [];
        for (const sel of ['.topbar', '.appbar', '#emulatorToolbar', '#panelToggles']) {
            for (const bar of document.querySelectorAll(sel)) {
                if (!visChain(bar)) continue;
                for (const b of bar.querySelectorAll('button, select, [role="tab"]')) {
                    if (seen.has(b) || closed(b) || !visChain(b)) continue;
                    const r = b.getBoundingClientRect();
                    if (r.width < 0.5 || r.height < 0.5) continue;
                    seen.add(b);
                    barBtns.push([b, r, sel]);
                }
            }
        }
        for (const [b, r, sel] of barBtns) {
            const id = name(b);
            if (r.right > vw + 1 || r.left < -1) { add('bar_button_offscreen', id, { bar: sel, left: Math.round(r.left), right: Math.round(r.right), vw }); continue; }
            if (r.bottom > vh + 1 || r.top < -1) { add('bar_button_offscreen_y', id, { bar: sel, top: Math.round(r.top), bottom: Math.round(r.bottom), vh }); continue; }
            if (b.disabled || getComputedStyle(b).pointerEvents === 'none') continue;
            const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
            if (!hit || !(hit === b || b.contains(hit))) add('bar_button_not_clickable', id, { bar: sel, by: hit ? name(hit) : 'nothing' });
        }
        for (let i = 0; i < barBtns.length; i++) {
            const [a, ar] = barBtns[i];
            for (let j = i + 1; j < barBtns.length; j++) {
                const [b, br] = barBtns[j];
                if (a.contains(b) || b.contains(a)) continue;
                const ox = Math.min(ar.right, br.right) - Math.max(ar.left, br.left);
                const oy = Math.min(ar.bottom, br.bottom) - Math.max(ar.top, br.top);
                if (ox > 3 && oy > 3) add('bar_buttons_overlap', name(a) + ' x ' + name(b), { ox: Math.round(ox), oy: Math.round(oy) });
            }
        }

        // 3. the page itself never scrolls sideways
        if (document.documentElement.scrollWidth > vw + 2) add('page_overflows_sideways', 'documentElement', { sw: document.documentElement.scrollWidth, vw });

        // 4. a DAW layout: one single-row HypnoDAW app bar above it that repeats nothing the layout's own control bar has,
        //    every view reachable exactly once, and the core HypnoDAW buttons on the bar itself (not folded away)
        if (emu !== 'default') {
            const shown = (el) => !!el && visChain(el) && el.getBoundingClientRect().width > 0.5;
            const own = OWN[emu] || {};
            const views = emu === 'gb' ? ['arrange', 'review', 'dj', 'looper', 'remix'] : ['arrange', 'session', 'mixer', 'review', 'dj', 'looper', 'remix'];
            for (const v of views) {
                const tab = document.querySelector('#emuViewTabs button[data-view="' + v + '"]');
                const ownBtn = own[v] ? document.querySelector(own[v]) : null;
                const n = [tab, ownBtn].filter(shown).length;
                if (n !== 1) add(n ? 'view_switch_duplicated' : 'view_unreachable', v, { emu });
            }
            for (const id of CORE) {
                const b = document.getElementById(id);
                if (!shown(b) || b.closest('.hx-more-pop')) add('appbar_core_button_missing', id, { emu });
            }
            for (const id of ['createMenuWrap', 'viewMenuWrap', 'optionsMenuWrap']) {
                const w = document.getElementById(id);
                if (!w || !w.closest('#appNav .hx-more-pop')) add('appbar_menu_not_in_more_folder', id, { emu });
            }
            for (const id of ['btnQuickSave', 'btnQuickExport']) {
                if (shown(document.getElementById(id))) add('appbar_repeats_file_menu', id, { emu });
            }
            const nav = document.getElementById('appNav');
            const nr = nav.getBoundingClientRect();
            if (nr.height > 48) add('appbar_too_tall', '#appNav', { h: Math.round(nr.height) });
            for (const b of nav.querySelectorAll('button, a')) {
                if (b.closest('.hx-more-pop, .top-pop') || !shown(b)) continue;
                const r = b.getBoundingClientRect();
                if (r.top < nr.top - 1 || r.bottom > nr.bottom + 1) add('appbar_not_single_row', name(b), { top: Math.round(r.top), bottom: Math.round(r.bottom), barTop: Math.round(nr.top), barBottom: Math.round(nr.bottom) });
            }
        }

        return { issues, scanned, bars: barBtns.length, view: HX.S.ui.view, band: document.documentElement.dataset.zoomBand || '' };
    }"""

    def _chrome_states(self, vw: int):
        """(layout, mode, named size, view, theme) for one viewport. Advanced mode covers every view; Simple mode and the
        light theme repeat the views whose top bar differs (geometry does not depend on the theme's colors)."""
        for emu in EMULATORS:
            views = GB_VIEWS if emu == "gb" else VIEWS
            for scale in NAMED_SCALES:
                for view in views:
                    yield emu, "advanced", scale, view, "dark"
                yield emu, "simple", scale, "arrange", "dark"
                yield emu, "simple", scale, "review", "dark"
            if vw == 1280:
                for view in views:
                    yield emu, "advanced", "xlarge", view, "light"
                yield emu, "simple", "large", "arrange", "light"

    def test_every_view_layout_named_size_and_mode_keeps_the_bars_on_screen_and_clickable(self) -> None:
        from playwright.sync_api import sync_playwright

        engines = _requested_engines()
        strict = os.environ.get("HX_BROWSER_JOB") == "1"
        all_issues: list[dict] = []
        ran_engines: list[str] = []
        states = 0
        seen_views: set[str] = set()

        with sync_playwright() as p:
            for eng_name in engines:
                launcher = getattr(p, eng_name, None)
                if launcher is None:
                    self.fail(f"Unknown Playwright engine: {eng_name}")
                try:
                    browser = launcher.launch(headless=True)
                except Exception as exc:
                    if strict or eng_name == "chromium":
                        raise
                    print(f"[matrix] skipping unavailable local engine {eng_name}: {exc}")
                    continue
                ran_engines.append(eng_name)
                try:
                    for vw, vh in CHROME_VIEWPORTS:
                        ctx = browser.new_context(viewport={"width": vw, "height": vh})
                        page = ctx.new_page()
                        page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
                        page_errors: list[str] = []
                        page.on("pageerror", lambda err: page_errors.append(str(err)))
                        page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                        page.wait_for_function("() => window.HX && HX.emulator && HX.renderDevices && HX.setScale", timeout=15000)
                        page.wait_for_timeout(300)
                        for emu, mode, scale, view, theme in self._chrome_states(vw):
                            label = f"{eng_name}|{vw}x{vh}|{theme}|{emu}|{mode}|{scale}|{view}"
                            res = page.evaluate(self._CHROME_AUDIT_JS, [emu, mode, scale, view, theme, label, OWN_VIEW_SWITCHES, list(APPBAR_CORE_IDS)])
                            states += 1
                            self.assertEqual(res["view"], view, f"{label}: the view did not switch")
                            self.assertGreater(res["scanned"], 5, f"{label}: almost no labelled buttons were scanned: {res}")
                            self.assertGreater(res["bars"], 3, f"{label}: almost no bar buttons were checked: {res}")
                            # Large is 87%: it must get the same top bar fit as the 90% step, not fall between the steps
                            self.assertEqual(res["band"], {"compact": "low", "comfortable": "low", "large": "90", "xlarge": "100"}[scale], label)
                            seen_views.add(view)
                            all_issues.extend(res["issues"])
                        if page_errors:
                            all_issues.append({"label": f"{eng_name}|{vw}x{vh}", "kind": "pageerror", "errors": page_errors[:5]})
                        ctx.close()
                finally:
                    browser.close()

        self.assertTrue(ran_engines, "No Playwright browser engine ran")
        self.assertEqual(seen_views, set(VIEWS), "every view must be covered")
        self.assertGreater(states, 500 * len(ran_engines), "the chrome matrix ran too few states")
        uniq: dict[tuple, dict] = {}
        for it in all_issues:
            uniq.setdefault((it.get("kind"), it.get("what")), it)
        self.assertEqual(
            all_issues,
            [],
            f"UI chrome matrix defects: {len(all_issues)} in {states} states across {ran_engines}; {len(uniq)} distinct:\n"
            + "\n".join(str(x) for x in list(uniq.values())[:40]),
        )

    # ── Desktop matrix: 4 window sizes x 7 views x Simple and Advanced x 4 themes, every engine ──
    _APPLIED_JS = """() => ({
        theme: document.documentElement.dataset.theme || '',
        mode: document.documentElement.dataset.layoutMode || (window.HX && HX.layoutMode ? HX.layoutMode.get() : ''),
        bg: getComputedStyle(document.body).backgroundColor,
        ink: getComputedStyle(document.body).color,
        vw: innerWidth, vh: innerHeight,
        tall: document.documentElement.scrollHeight,
    })"""

    def _engine_browsers(self, p):
        """(engine name, launched browser) for every engine asked for. Chromium, and every engine in CI, must launch."""
        strict = os.environ.get("HX_BROWSER_JOB") == "1"
        for eng_name in _requested_engines():
            launcher = getattr(p, eng_name, None)
            if launcher is None:
                self.fail(f"Unknown Playwright engine: {eng_name}")
            try:
                browser = launcher.launch(headless=True)
            except Exception as exc:
                if strict or eng_name == "chromium":
                    raise
                print(f"[matrix] skipping unavailable local engine {eng_name}: {exc}")
                continue
            try:
                yield eng_name, browser
            finally:
                browser.close()

    def _desktop_page(self, browser, vw: int, vh: int, page_errors: list[str]):
        ctx = browser.new_context(viewport={"width": vw, "height": vh})
        page = ctx.new_page()
        page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
        page.wait_for_function("() => window.HX && HX.emulator && HX.renderDevices && HX.setScale && HX.setTheme && HX.layoutMode", timeout=15000)
        page.wait_for_timeout(300)
        return ctx, page

    def _report(self, all_issues: list[dict], states: int, ran_engines: list[str], what: str) -> None:
        uniq: dict[tuple, dict] = {}
        for it in all_issues:
            uniq.setdefault((it.get("kind"), it.get("what")), it)
        self.assertEqual(
            all_issues,
            [],
            f"{what}: {len(all_issues)} defects in {states} states across {ran_engines}; {len(uniq)} distinct:\n"
            + "\n".join(str(x) for x in list(uniq.values())[:40]),
        )

    def test_four_desktop_sizes_every_view_both_modes_and_all_four_themes_keep_the_bars_usable(self) -> None:
        """1024x768, 1280x800, 1440x900 and 1920x1080 x Arrange, Session, Mixer, Review, DJ, Looper and Remix x Simple and
        Advanced x Dark, Light, Paper and Session-Classic (224 states an engine), at the default size: the window size,
        the mode and the theme really apply, no button text is cut off, no icon collapses, every top and bottom bar
        button is on screen, clear of its neighbors and clickable, the page never scrolls sideways or grows taller than
        the window, and nothing throws."""
        from playwright.sync_api import sync_playwright

        all_issues: list[dict] = []
        ran_engines: list[str] = []
        states = 0
        with sync_playwright() as p:
            for eng_name, browser in self._engine_browsers(p):
                ran_engines.append(eng_name)
                page_errors: list[str] = []
                looks: dict[str, set] = {t: set() for t in ALL_THEMES}
                ctx, page = self._desktop_page(browser, *DESKTOP_VIEWPORTS[0], page_errors)
                for vw, vh in DESKTOP_VIEWPORTS:
                    page.set_viewport_size({"width": vw, "height": vh})
                    page.wait_for_function("([w, h]) => innerWidth === w && innerHeight === h", arg=[vw, vh], timeout=5000)
                    for mode in LAYOUT_MODES:
                        for theme in ALL_THEMES:
                            for view in VIEWS:
                                label = f"{eng_name}|{vw}x{vh}|{theme}|default|{mode}|xlarge|{view}"
                                res = page.evaluate(self._CHROME_AUDIT_JS, ["default", mode, "xlarge", view, theme, label, OWN_VIEW_SWITCHES, list(APPBAR_CORE_IDS)])
                                got = page.evaluate(self._APPLIED_JS)
                                states += 1
                                self.assertEqual(res["view"], view, f"{label}: the view did not switch")
                                self.assertEqual((got["theme"], got["mode"]), (theme, mode), f"{label}: the theme or the mode did not apply: {got}")
                                self.assertEqual((got["vw"], got["vh"]), (vw, vh), f"{label}: the window size did not apply: {got}")
                                self.assertEqual(res["band"], "100", f"{label}: the default size must use the full-size top bar")
                                self.assertGreater(res["scanned"], 5, f"{label}: almost no labelled buttons were scanned: {res}")
                                self.assertGreater(res["bars"], 3, f"{label}: almost no bar buttons were checked: {res}")
                                self.assertNotEqual(got["bg"], got["ink"], f"{label}: the page text has the page's own color: {got}")
                                if got["tall"] > vh + 2:
                                    res["issues"].append({"label": label, "kind": "page_taller_than_window", "what": "documentElement", "sh": got["tall"], "vh": vh})
                                looks[theme].add(got["bg"])
                                all_issues.extend(res["issues"])
                ctx.close()
                # each theme has one page color, whatever the view, mode and window size, and no two themes share it
                self.assertEqual({t: len(v) for t, v in looks.items()}, {t: 1 for t in ALL_THEMES}, f"{eng_name}: a theme's page color changed with the view, mode or size: {looks}")
                self.assertEqual(len(set().union(*looks.values())), len(ALL_THEMES), f"{eng_name}: two themes share a page color: {looks}")
                if page_errors:
                    all_issues.append({"label": eng_name, "kind": "pageerror", "what": page_errors[0][:120], "errors": page_errors[:5]})

        self.assertTrue(ran_engines, "No Playwright browser engine ran")
        want = len(DESKTOP_VIEWPORTS) * len(LAYOUT_MODES) * len(ALL_THEMES) * len(VIEWS)
        self.assertEqual(states, want * len(ran_engines), "the desktop matrix must run every state in every engine")
        print(f"\n[matrix] desktop matrix: {states} states ({want} an engine) across {ran_engines}, {len(all_issues)} defects")
        self._report(all_issues, states, ran_engines, "Desktop matrix (4 sizes x 7 views x 2 modes x 4 themes)")

    def test_full_hd_window_keeps_every_layouts_bars_usable_in_every_view(self) -> None:
        """1920x1080 is the usual desktop monitor and the chrome matrix above stops at 1440x900: all 7 layouts x every
        view of the layout x Simple and Advanced, in the four themes (each layout takes the next theme, so every theme
        is seen with a DAW layout), plus the smallest named size in every layout."""
        from playwright.sync_api import sync_playwright

        vw, vh = 1920, 1080
        all_issues: list[dict] = []
        ran_engines: list[str] = []
        states = 0
        with sync_playwright() as p:
            for eng_name, browser in self._engine_browsers(p):
                ran_engines.append(eng_name)
                page_errors: list[str] = []
                ctx, page = self._desktop_page(browser, vw, vh, page_errors)
                for n, emu in enumerate(EMULATORS):
                    views = GB_VIEWS if emu == "gb" else VIEWS
                    theme = ALL_THEMES[n % len(ALL_THEMES)]
                    todo = [(mode, "xlarge", view) for mode in LAYOUT_MODES for view in views] + [("advanced", "compact", views[0]), ("advanced", "compact", views[-1])]
                    for mode, scale, view in todo:
                        label = f"{eng_name}|{vw}x{vh}|{theme}|{emu}|{mode}|{scale}|{view}"
                        res = page.evaluate(self._CHROME_AUDIT_JS, [emu, mode, scale, view, theme, label, OWN_VIEW_SWITCHES, list(APPBAR_CORE_IDS)])
                        got = page.evaluate(self._APPLIED_JS)
                        states += 1
                        self.assertEqual(res["view"], view, f"{label}: the view did not switch")
                        self.assertEqual((got["theme"], got["mode"], got["vw"], got["vh"]), (theme, mode, vw, vh), f"{label}: {got}")
                        self.assertEqual(res["band"], {"compact": "low", "xlarge": "100"}[scale], label)
                        self.assertGreater(res["scanned"], 5, f"{label}: almost no labelled buttons were scanned: {res}")
                        self.assertGreater(res["bars"], 3, f"{label}: almost no bar buttons were checked: {res}")
                        all_issues.extend(res["issues"])
                ctx.close()
                if page_errors:
                    all_issues.append({"label": eng_name, "kind": "pageerror", "what": page_errors[0][:120], "errors": page_errors[:5]})

        self.assertTrue(ran_engines, "No Playwright browser engine ran")
        self.assertGreater(states, 90 * len(ran_engines), "the 1920x1080 pass ran too few states")
        print(f"\n[matrix] 1920x1080, all layouts: {states} states across {ran_engines}, {len(all_issues)} defects")
        self._report(all_issues, states, ran_engines, "1920x1080 (7 layouts x views x 2 modes)")

    def test_named_size_saved_from_an_earlier_session_reports_its_real_zoom(self) -> None:
        """A saved Large/Comfortable/Compact size (hx_ui_scale, no percentage) must boot with its real zoom
        (87/77/70%), not 100%, and with the matching top bar fit band."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                for scale, pct, band in (("large", "87", "90"), ("comfortable", "77", "low"), ("compact", "70", "low"), ("xlarge", "100", "100")):
                    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                    page = ctx.new_page()
                    page.add_init_script(
                        "try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));"
                        f" localStorage.setItem('hx_ui_scale', '{scale}'); localStorage.removeItem('hx.uiZoom'); }} catch (e) {{}}"
                    )
                    page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                    page.wait_for_function("() => window.HX && HX.getUiZoomPct", timeout=15000)
                    got = page.evaluate("() => ({ zoom: document.documentElement.dataset.uiZoom, band: document.documentElement.dataset.zoomBand, scale: document.documentElement.dataset.scale, pct: String(HX.getUiZoomPct()), readout: (document.getElementById('btnZoomVal') || {}).textContent || '' })")
                    self.assertEqual((got["scale"], got["zoom"], got["band"], got["pct"]), (scale, pct, band, pct), f"{scale}: {got}")
                    self.assertEqual(got["readout"], pct + "%", f"{scale}: zoom readout {got}")
                    ctx.close()
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
