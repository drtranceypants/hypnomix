"""Cross-engine (Chromium + WebKit), multi-viewport, multi-theme, multi-layout, multi-zoom UI geometry gate.

Prevents regressions like:
  - Browser sticky/footer rows (e.g. Scan DAW Projects…) overlapping category rows (MIDI Effects, Drums, etc.)
  - Unstyled/half-width browser action buttons (e.g. Missing Files…)
  - Device cards (e.g. Hypnomix Limiter with visualizer + knobs + Gain Reduction readout) crushing .params or clipping .outs
  - Squished .dev-add ("Add a plug-in") targets
  - Clipped topbar/appbar/status-bar buttons or collapsed 0x0 SVGs across devices, OS engines, themes, layouts, and zooms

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
            """(label) => {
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

                // 4. All non-default layout options must show View Mode tabs & core HypnoDAW buttons in the single .appbar
                if (curEmu !== 'default') {
                    const emuTabs = document.getElementById('emuViewTabs');
                    const emuBtns = document.getElementById('emuQuickBtns');
                    if (!emuTabs || !vis(emuTabs)) {
                        issues.push({ label, kind: 'missing_emu_view_tabs', curEmu });
                    } else {
                        const requiredViews = curEmu === 'gb' ? ['arrange', 'review'] : ['arrange', 'session', 'mixer', 'review'];
                        for (const v of requiredViews) {
                            const b = emuTabs.querySelector(`button[data-view="${v}"]`);
                            if (!b || !vis(b)) {
                                issues.push({ label, kind: 'missing_emu_view_tab', curEmu, view: v });
                            } else {
                                const br = b.getBoundingClientRect();
                                if (br.right > vw + 2) issues.push({ label, kind: 'emu_view_tab_offscreen', curEmu, view: v, right: Math.round(br.right), vw });
                                if (b.scrollWidth > b.clientWidth + 2) issues.push({ label, kind: 'emu_view_tab_clipped', curEmu, view: v, sw: b.scrollWidth, cw: b.clientWidth });
                            }
                        }
                    }
                    if (!emuBtns || !vis(emuBtns)) {
                        issues.push({ label, kind: 'missing_emu_quick_btns', curEmu });
                    } else {
                        for (const id of ['emuBtnScan', 'emuBtnTheme', 'emuBtnZoom']) {
                            const b = document.getElementById(id);
                            if (!b || !vis(b)) {
                                issues.push({ label, kind: 'missing_emu_quick_btn', curEmu, id });
                            } else {
                                const br = b.getBoundingClientRect();
                                if (br.right > vw + 2) issues.push({ label, kind: 'emu_quick_btn_offscreen', curEmu, id, right: Math.round(br.right), vw });
                                if (b.scrollWidth > b.clientWidth + 2) issues.push({ label, kind: 'emu_quick_btn_clipped', curEmu, id, sw: b.scrollWidth, cw: b.clientWidth });
                            }
                        }
                    }
                }

                return issues;
            }""",
            label,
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
                            localStorage.setItem('hx.tour', 'done');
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


if __name__ == "__main__":
    unittest.main()
