"""Real-Chrome Playwright regression tests for all 7 DAW Emulator layouts.

Verifies:
  1. Zero track-header horizontal/vertical overflow, meter overlap, or .val clipping
     across all 7 emulators (default, ableton, logic, pt, gb, fl, reaper) with
     MPE active and mini-muted tracks present.
  2. Authentic per-DAW default workspace layouts (Logic Inspector open, PT/FL/REAPER
     full-height Arrange, Assistant collapsed in non-default emulators).
  3. Core plug-and-play target-DAW hotkeys act on the real UI panes (Ableton Tab,
     Logic I/Y/B/X/E, PT-style Cmd+=/F2/F4, FL F5/F6/F7/F9/L, REAPER Cmd+M/Cmd+Alt+X).
  4. One unified single-row HypnoDAW app bar above all 6 layouts (Chromium and WebKit, 1024x768 to 1440x900):
     nothing the layout's own control bar already has is repeated, every view switches with one click, Create /
     View / Options open from the More folder, and nothing is clipped or laid over anything else.
  5. Switching HypnoDAW Native -> a layout preset leaves the exact same panels as reloading with that preset saved,
     in Simple and Advanced Mode.
  6. Theme / Zoom popovers in every layout (Chromium and WebKit, 1024x768 to 1920x1080): a plain note explains that
     the layout keeps its DAW's colors and accent, Theme / Accent picks show when back in HypnoDAW Native, both
     popovers stay on screen and close on Escape and outside clicks, and only one menu is open at a time.
  7. Rapid switching across all layouts and Simple <-> Advanced leaks no DOM nodes, listeners or observers, and
     Ableton's deduplicated app bar is the same on first load and after a reload.
"""
from __future__ import annotations

import functools
import http.server
import os
import threading
import unittest
from pathlib import Path

from tests import _timeouts  # how long a program may take here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
EMULATORS = ("default", "ableton", "logic", "pt", "gb", "fl", "reaper")
LAYOUTS = EMULATORS[1:]
CLICK_MS = _timeouts.scaled(3) * 1000   # a click waits this long for its button; a slow test Mac was over 3 s once
ALL_VIEWS = ("arrange", "session", "mixer", "review", "dj", "looper", "remix")
GB_VIEWS = ("arrange", "review", "dj", "looper", "remix")   # GB-style has no Session or Mixer view
# The view switches each layout's own control bar already has: the HypnoDAW app bar above it must not repeat them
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
APPBAR_VIEWPORTS = ((1024, 768), (1280, 800), (1440, 900))


def _ui_engines() -> list[str]:
    env = os.environ.get("HX_UI_ENGINES", "").strip()
    return [e.strip() for e in env.split(",") if e.strip()] if env else ["chromium", "webkit"]


def _playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


@unittest.skipUnless(_playwright_available(), "playwright not installed in this Python environment")
class DawEmulatorGeometryAndHotkeysBrowserTests(unittest.TestCase):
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

    def test_all_emulators_zero_header_overflow_and_authentic_workspaces(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="chrome", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            try:
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
                page.wait_for_function("() => window.HX && HX.emulator", timeout=15000)
                page.evaluate("""() => {
                    localStorage.setItem('hx.tourPrompted', '1');
                    localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));
                    document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove());
                    if (HX.layoutMode) HX.layoutMode.set('advanced');
                    if (HX.mpe) {
                        HX.mpe.available = () => true;
                        HX.mpe.state = HX.mpe.state || {};
                        const ts = (HX.S && HX.S.session && HX.S.session.tracks) || [];
                        if (ts[0]) { ts[0].kind = 'midi'; HX.mpe.state[ts[0].id] = { zone: 'lower', members: 15 }; }
                        if (ts[1]) { ts[1].kind = 'midi'; HX.mpe.state[ts[1].id] = { zone: 'off', members: 15 }; }
                        if (ts[2]) { ts[2].mute = true; ts[2].miniMuted = true; }
                    }
                }""")

                for emu in EMULATORS:
                    page.evaluate(f"() => {{ HX.emulator.set('{emu}', {{ silent: true }}); if (HX.setView) HX.setView('arrange'); }}")
                    page.wait_for_timeout(120)
                    page.evaluate("""() => {
                        const ts = (HX.S && HX.S.session && HX.S.session.tracks) || [];
                        if (HX.tv && HX.tv.set) {
                            if (ts[0]) HX.tv.set(ts[0], 94);
                            if (ts[1]) HX.tv.set(ts[1], 94);
                            if (ts[3]) HX.tv.set(ts[3], 62);
                        }
                        if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
                    }""")
                    page.wait_for_timeout(80)

                    res = page.evaluate("""(emu) => {
                        const vis = el => {
                            if (!el || el.hidden) return false;
                            const cs = getComputedStyle(el);
                            if (cs.display === 'none' || cs.visibility === 'hidden') return false;
                            const r = el.getBoundingClientRect();
                            return r.width > 0.5 && r.height > 0.5;
                        };
                        const issues = [];
                        for (const th of Array.from(document.querySelectorAll('.th')).filter(vis)) {
                            const tr = th.getBoundingClientRect();
                            const tid = th.getAttribute('data-hk') || 'th';
                            const meter = th.querySelector('.meter-v');
                            const mr = (meter && vis(meter)) ? meter.getBoundingClientRect() : null;
                            for (const c of Array.from(th.querySelectorAll('button, input, select, .val, .emu-pan-mini, .emu-pt-badge')).filter(vis)) {
                                const cr = c.getBoundingClientRect();
                                let clipRight = tr.right;
                                let p = c.parentElement;
                                while (p && p !== th) {
                                    const pcs = getComputedStyle(p);
                                    if (pcs.overflow === 'hidden' || pcs.overflowX === 'hidden') clipRight = Math.min(clipRight, p.getBoundingClientRect().right);
                                    p = p.parentElement;
                                }
                                if (cr.right > clipRight + 2) issues.push({ emu, tid, kind: 'overflow_x', el: c.className });
                                if (cr.bottom > tr.bottom + 2 || cr.top < tr.top - 2) issues.push({ emu, tid, kind: 'overflow_y', el: c.className });
                                if (mr && c !== meter) {
                                    const ox = Math.min(cr.right, mr.right) - Math.max(cr.left, mr.left);
                                    const oy = Math.min(cr.bottom, mr.bottom) - Math.max(cr.top, mr.top);
                                    if (ox > 1.5 && oy > 1.5) issues.push({ emu, tid, kind: 'meter_overlap', el: c.className });
                                }
                                if (c.classList.contains('val') && c.scrollWidth > c.clientWidth + 1.5) {
                                    issues.push({ emu, tid, kind: 'val_clip', txt: c.textContent });
                                }
                            }
                        }
                        const app = document.getElementById('app');
                        const insp = document.getElementById('logicInspectorPane');
                        if (emu !== 'default' && app && !app.classList.contains('dock-min')) {
                            issues.push({ emu, kind: 'assistant_not_minimized' });
                        }
                        if (emu === 'logic' && (!insp || !vis(insp))) {
                            issues.push({ emu, kind: 'logic_inspector_closed_by_default' });
                        }
                        return issues;
                    }""", emu)
                    self.assertEqual(res, [], f"Emulator {emu} geometry/workspace defects: {res}")

                # Plug-and-play hotkey spot-checks across target DAWs
                page.evaluate("() => { HX.emulator.set('ableton', { silent: true }); HX.setView('arrange'); document.body.focus(); }")
                page.wait_for_timeout(80)
                page.keyboard.press("Tab")
                page.wait_for_timeout(80)
                self.assertEqual(page.evaluate("() => HX.S.ui.view"), "session", "Ableton Tab must switch to Session")
                page.keyboard.press("Tab")
                page.wait_for_timeout(80)
                self.assertEqual(page.evaluate("() => HX.S.ui.view"), "arrange", "Ableton Tab must switch back to Arrange")

                page.evaluate("() => { HX.emulator.set('logic', { silent: true }); HX.setView('arrange'); document.body.focus(); }")
                page.wait_for_timeout(80)
                page.keyboard.press("e")
                page.wait_for_timeout(80)
                self.assertEqual(
                    page.evaluate("() => ({ open: !document.getElementById('app').classList.contains('bottom-min'), tab: HX.S.ui.bottom })"),
                    {"open": True, "tab": "clip"},
                    "Logic E must open Editors (clip bottom tab)",
                )
                page.keyboard.press("i")
                page.wait_for_timeout(80)
                self.assertFalse(page.evaluate("() => document.getElementById('app').classList.contains('logic-inspector-open')"), "Logic I must toggle Inspector off")

                # Mixer fader & 0 dB unity alignment across channels, returns, and Master
                for emu in ("logic", "pt", "reaper", "fl", "ableton", "default"):
                    page.evaluate(f"() => {{ HX.emulator.set('{emu}', {{ silent: true }}); HX.setView('mixer'); }}")
                    page.wait_for_timeout(160)
                    align = page.evaluate("""() => {
                        const strips = Array.from(document.querySelectorAll('.strip'));
                        const rows = [];
                        for (const s of strips) {
                            const f = s.querySelector('.fader');
                            const u = s.querySelector('.fader-wrap .unity, .fader .zero');
                            if (!f || !u) continue;
                            const fr = f.getBoundingClientRect();
                            const ur = u.getBoundingClientRect();
                            if (fr.height <= 0) continue;
                            rows.push({
                                master: s.classList.contains('master'),
                                top: Math.round(fr.top),
                                bot: Math.round(fr.bottom),
                                unity: Math.round(ur.top),
                            });
                        }
                        if (rows.length < 2) return { ok: false, reason: 'too_few_strips', count: rows.length };
                        const tops = rows.map(r => r.top);
                        const bots = rows.map(r => r.bot);
                        const unities = rows.map(r => r.unity);
                        const dTop = Math.max(...tops) - Math.min(...tops);
                        const dBot = Math.max(...bots) - Math.min(...bots);
                        const dUni = Math.max(...unities) - Math.min(...unities);
                        // Also verify mixer meter canvases fill >= 80% of fader height (never stuck at 30px)
                        let shortMeter = null;
                        for (const s of strips) {
                            const f = s.querySelector('.fader');
                            const m = s.querySelector('canvas.meter');
                            if (!f || !m) continue;
                            const fh = f.getBoundingClientRect().height;
                            const mh = m.getBoundingClientRect().height;
                            if (fh > 60 && mh < fh * 0.8) {
                                shortMeter = { fh: Math.round(fh), mh: Math.round(mh) };
                                break;
                            }
                        }
                        // Also verify Master 0.0 dB fader cap center sits within 2px of its 0 dB unity line (fail loudly if missing)
                        let capOff = 'missing_master';
                        const masterStrip = document.querySelector('.strip.master');
                        if (masterStrip) {
                            const cap = masterStrip.querySelector('.fader .cap');
                            const uni = masterStrip.querySelector('.fader-wrap .unity, .fader .zero');
                            if (cap && uni) {
                                const cr = cap.getBoundingClientRect();
                                const ur = uni.getBoundingClientRect();
                                const delta = Math.abs((cr.top + cr.height / 2) - (ur.top + ur.height / 2));
                                capOff = delta > 2 ? (Math.round(delta * 10) / 10) : null;
                            } else {
                                capOff = 'missing_cap_or_unity';
                            }
                        }
                        return { ok: dTop <= 2 && dBot <= 2 && dUni <= 2 && !shortMeter && capOff === null, dTop, dBot, dUni, shortMeter, capOff, count: rows.length };
                    }""")
                    self.assertTrue(align.get("ok"), f"Emulator {emu} mixer fader/0dB misaligned: {align}")

                    # Verify Wave 18-19 per-DAW mixer authenticity invariants
                    if emu == "pt":
                        pt_order = page.evaluate("""() => {
                            const s = document.querySelector('.strip:not(.master)');
                            const io = s && s.querySelector('.pt-strip-io');
                            const pan = s && s.querySelector('.s-pan');
                            if (!io || !pan) return { ok: false, reason: 'missing_io_or_pan' };
                            const ir = io.getBoundingClientRect(), pr = pan.getBoundingClientRect();
                            return { ok: ir.height > 20 && ir.bottom <= pr.top + 4, ioBot: ir.bottom, panTop: pr.top };
                        }""")
                        self.assertTrue(pt_order.get("ok"), f"PT I/O must sit above Pan: {pt_order}")
                    if emu == "fl":
                        fl_master = page.evaluate("""() => {
                            const m = document.querySelector('.strip.master');
                            const ch = document.querySelector('.strip:not(.master)');
                            if (!m || !ch) return { ok: false };
                            return { ok: m.getBoundingClientRect().left < ch.getBoundingClientRect().left };
                        }""")
                        self.assertTrue(fl_master.get("ok"), f"FL Master strip must be docked on the left: {fl_master}")
                    if emu in ("ableton", "logic", "pt", "fl", "reaper"):
                        btn_fs = page.evaluate("""() => {
                            const b = document.querySelector('.mx-bar .mx-bar-btn');
                            return b ? parseFloat(getComputedStyle(b).fontSize) : 0;
                        }""")
                        self.assertLessEqual(btn_fs, 12.0, f"Emulator {emu} mixer toolbar font-size too large: {btn_fs}px")

                    # Verify Pan & Width value pairing on emulators showing both knobs (ableton, fl, reaper, default)
                    if emu in ("ableton", "fl", "reaper", "default"):
                        pan_pair = page.evaluate("""() => {
                            const s = document.querySelector('.strip:not(.master)');
                            if (!s) return { ok: false, reason: 'no_strip' };
                            const panRow = s.querySelector('.pan-stereo-row');
                            const widthRow = s.querySelector('.pan-stereo-val');
                            const panTxt = (panRow && panRow.textContent || '').trim();
                            const widthTxt = (widthRow && widthRow.textContent || '').trim();
                            return { ok: !panTxt.includes('%') && widthTxt.includes('%'), panTxt, widthTxt };
                        }""")
                        self.assertTrue(pan_pair.get("ok"), f"Emulator {emu} Pan/Width value pairing broken: {pan_pair}")

                ctx.close()
            finally:
                browser.close()

    def test_plug_and_play_hotkeys_and_single_browser_selection(self):
        """Real-Chrome regression gate for plug-and-play hotkeys across all 6 DAWs + single active browser item."""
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
                page.evaluate("() => { if (HX.layoutMode) HX.layoutMode.set('advanced'); }")

                def enter(emu):
                    page.evaluate(f"() => {{ HX.emulator.set('{emu}', {{ silent: true }}); if (HX.setView) HX.setView('arrange'); if (HX.select && HX.S.session.tracks[0]) HX.select(HX.S.session.tracks[0].id); document.body.focus(); }}")
                    page.wait_for_timeout(100)

                def st():
                    return page.evaluate("""() => {
                        const app = document.getElementById('app');
                        const insp = document.getElementById('logicInspectorPane');
                        const activeBr = document.querySelectorAll('#browser .br-cat.on, #browser .br-cat.sel, #browser .br-row.on').length;
                        return {
                            view: HX.S && HX.S.ui && HX.S.ui.view,
                            browserOpen: app ? !app.classList.contains('browser-min') : false,
                            bottomOpen: app ? !app.classList.contains('bottom-min') : false,
                            bottomTab: (HX.S && HX.S.ui && HX.S.ui.bottom) || 'devices',
                            logicInsp: !!(app && app.classList.contains('logic-inspector-open') && insp && !insp.hidden),
                            ptMode: document.querySelector('.emu-pt-mode.on')?.textContent?.trim() || null,
                            activeBr,
                        };
                    }""")

                # Logic-style: I (Inspector), Y (Library), B (Smart Controls), X (Mixer), E (Editors)
                enter("logic")
                self.assertTrue(st()["logicInsp"])
                page.keyboard.press("i"); page.wait_for_timeout(60)
                self.assertFalse(st()["logicInsp"])
                page.keyboard.press("i"); page.wait_for_timeout(60)
                self.assertTrue(st()["logicInsp"])
                page.keyboard.press("x"); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "mixer")
                page.keyboard.press("x"); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "arrange")
                page.keyboard.press("e"); page.wait_for_timeout(60)
                self.assertTrue(st()["bottomOpen"] and st()["bottomTab"] == "clip")

                # GB-style: Y (Library), B (Smart Controls), E (Editors)
                enter("gb")
                self.assertLessEqual(st()["activeBr"], 1, "GB browser must highlight at most 1 active category")
                page.keyboard.press("y"); page.wait_for_timeout(60)
                self.assertFalse(st()["browserOpen"])
                page.keyboard.press("e"); page.wait_for_timeout(60)
                self.assertTrue(st()["bottomOpen"] and st()["bottomTab"] == "clip")

                # PT-style: Cmd+= (Mix/Edit), F1-F4 modes
                enter("pt")
                page.keyboard.press("Meta+="); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "mixer")
                page.keyboard.press("Meta+="); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "arrange")
                page.keyboard.press("F2"); page.wait_for_timeout(60)
                self.assertEqual(st()["ptMode"], "SLIP")
                page.keyboard.press("F4"); page.wait_for_timeout(60)
                self.assertEqual(st()["ptMode"], "GRID")

                # Ableton Live: Tab (Session/Arrange), Shift+Tab (Device/Clip), Cmd+Opt+B/L
                enter("ableton")
                page.keyboard.press("Tab"); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "session")
                page.keyboard.press("Tab"); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "arrange")
                t0 = st()["bottomTab"]
                page.keyboard.press("Shift+Tab"); page.wait_for_timeout(60)
                self.assertNotEqual(st()["bottomTab"], t0)

                # FL-style: single active browser row, F9/F6/F5/F7
                enter("fl")
                self.assertLessEqual(st()["activeBr"], 1, "FL browser must highlight at most 1 active category")
                page.keyboard.press("F9"); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "mixer")
                page.keyboard.press("F6"); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "session")
                page.keyboard.press("F5"); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "arrange")
                page.keyboard.press("F7"); page.wait_for_timeout(60)
                self.assertTrue(st()["bottomOpen"] and st()["bottomTab"] == "clip")

                # REAPER: Cmd+M (Mixer), Cmd+Opt+X (Media Explorer), F (FX Chain)
                enter("reaper")
                page.keyboard.press("Meta+m"); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "mixer")
                page.keyboard.press("Meta+m"); page.wait_for_timeout(60)
                self.assertEqual(st()["view"], "arrange")
                page.keyboard.press("Meta+Alt+x"); page.wait_for_timeout(60)
                self.assertTrue(st()["browserOpen"])
                page.keyboard.press("f"); page.wait_for_timeout(60)
                self.assertTrue(st()["bottomOpen"] and st()["bottomTab"] == "devices")

                ctx.close()
            finally:
                browser.close()


    def _open_emulator_page(self, p):
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
        page.goto(f"http://127.0.0.1:{self.port}/index.html", wait_until="load", timeout=20000)
        page.wait_for_function("() => window.HX && HX.emulator", timeout=15000)
        page.evaluate("() => { document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(e => e.remove()); if (HX.layoutMode) HX.layoutMode.set('advanced'); }")
        return browser, page

    def test_reaper_tcp_fx_button_opens_fx_chain_and_io_buttons_fit(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_emulator_page(p)
            try:
                page.evaluate("() => { HX.emulator.set('reaper', { silent: true }); HX.setView('arrange'); }")
                page.wait_for_timeout(250)

                # Every non-master header: FX + I/O buttons exist, carry Routing info, and stay inside the header box.
                audit = page.evaluate("""() => {
                    const out = [];
                    for (const th of document.querySelectorAll('.th.emu-th-reaper')) {   // track headers only (not automation-lane headers)
                        const tr = th.getBoundingClientRect();
                        if (tr.width < 1 || tr.height < 1) continue;
                        const fx = th.querySelector('button.emu-rpr-fx'), io = th.querySelector('button.emu-rpr-io');
                        const name = (fx && fx.getAttribute('aria-label') || '').replace('FX Chain for ', '');
                        const inside = (b) => { if (!b) return true; const r = b.getBoundingClientRect(); return r.left >= tr.left - 1 && r.right <= tr.right + 1 && r.top >= tr.top - 1 && r.bottom <= tr.bottom + 1; };
                        out.push({ name, hasFx: !!fx, hasIo: !!io, info: io ? (io.getAttribute('data-info') || '') : null,
                                   fxIn: inside(fx), ioIn: inside(io), master: th.classList.contains('master') });
                    }
                    return out;
                }""")
                self.assertTrue(audit, "no REAPER track headers rendered")
                tracks = [a for a in audit if not a["master"]]
                self.assertGreaterEqual(len(tracks), 3, f"expected several non-master track headers: {audit}")
                for a in tracks:
                    self.assertTrue(a["hasFx"], f"REAPER header missing FX button: {a}")
                    self.assertTrue(a["hasIo"], f"REAPER header missing I/O button: {a}")
                    self.assertIn("Routing", a["info"] or "", f"I/O button data-info must describe Routing: {a}")
                    self.assertTrue(a["fxIn"], f"FX button overflows its track header: {a}")
                    self.assertTrue(a["ioIn"], f"I/O button overflows its track header: {a}")

                # Clicking FX with the bottom panel collapsed must reveal the Devices / FX chain.
                page.evaluate("() => { const a = document.getElementById('app'); if (!a.classList.contains('bottom-min')) HX.toggleBottom(); HX.S.ui.bottom = 'clip'; }")
                page.wait_for_timeout(150)
                self.assertTrue(page.evaluate("() => document.getElementById('app').classList.contains('bottom-min')"), "test precondition: bottom panel collapsed")
                btn = page.locator(".th button.emu-rpr-fx").first
                btn.scroll_into_view_if_needed()
                btn.click()
                page.wait_for_timeout(300)
                st = page.evaluate("""() => {
                    const d = document.getElementById('devices'), r = d ? d.getBoundingClientRect() : { width: 0, height: 0 };
                    const cs = d ? getComputedStyle(d) : { display: 'none', visibility: 'hidden' };
                    return { bottom: HX.S.ui.bottom, min: document.getElementById('app').classList.contains('bottom-min'),
                             visible: !!d && r.width > 20 && r.height > 20 && cs.display !== 'none' && cs.visibility !== 'hidden' };
                }""")
                self.assertEqual(st["bottom"], "devices", f"FX button must switch the bottom panel to Devices: {st}")
                self.assertFalse(st["min"], f"FX button must un-collapse the bottom panel: {st}")
                self.assertTrue(st["visible"], f"Devices / FX chain panel must be visible after clicking FX: {st}")
            finally:
                browser.close()

    def test_fl_channel_rack_swing_group_filter_and_pan_knobs(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_emulator_page(p)
            try:
                page.evaluate("() => { HX.emulator.set('fl', { silent: true }); HX.setView('session'); }")
                page.wait_for_selector(".fl-rack-row", timeout=5000)
                page.wait_for_timeout(150)

                kinds = page.evaluate("() => HX.S.session.tracks.filter(t => !t.isMaster && !t.isReturn).map(t => t.kind)")
                n_all = len(kinds)
                n_audio = sum(1 for k in kinds if k != "midi")
                n_midi = sum(1 for k in kinds if k == "midi")
                self.assertGreater(n_audio, 0)
                self.assertGreater(n_midi, 0, "demo project needs a MIDI track to exercise the group filter")

                rows = lambda: page.locator(".fl-rack-row").count()  # noqa: E731
                self.assertEqual(rows(), n_all, "Channel Rack must list every track under 'All'")

                # Every row carries exactly one pan knob exposed as a slider.
                pan = page.evaluate("""() => [...document.querySelectorAll('.fl-rack-row')].map(r => {
                    const k = r.querySelectorAll('.fl-rack-pan');
                    return { n: k.length, role: k[0] && k[0].getAttribute('role'), now: k[0] && k[0].getAttribute('aria-valuenow') };
                })""")
                for i, r in enumerate(pan):
                    self.assertEqual(r["n"], 1, f"row {i} must have exactly one .fl-rack-pan: {r}")
                    self.assertEqual(r["role"], "slider", f"row {i} pan knob must have role=slider: {r}")
                    self.assertIsNotNone(r["now"], f"row {i} pan knob must expose aria-valuenow: {r}")

                # Swing slider -> label.
                page.evaluate("""() => { const s = document.querySelector('.fl-rack-swing'); s.value = '37'; s.dispatchEvent(new Event('input', { bubbles: true })); }""")
                self.assertEqual(page.locator(".fl-rack-swing-lbl").inner_text().strip(), "Swing 37%")

                # Group filter.
                sel = page.locator(".fl-rack-group-sel")
                self.assertEqual(sel.locator("option").all_inner_texts(), ["All", "Audio", "MIDI / Synth"])
                sel.select_option("Audio")
                page.wait_for_timeout(150)
                self.assertEqual(rows(), n_audio, "'Audio' filter must hide the MIDI channels")
                self.assertLess(rows(), n_all)
                audio_kinds = page.evaluate("""() => [...document.querySelectorAll('.fl-rack-row .fl-rack-ch')].map(b => (HX.S.session.tracks.find(t => t.name === b.textContent) || {}).kind)""")
                self.assertNotIn("midi", audio_kinds, f"'Audio' filter still shows MIDI channels: {audio_kinds}")
                # Each filtered row still has its pan slider (rack is rebuilt on filter change).
                self.assertEqual(page.locator(".fl-rack-row .fl-rack-pan[role='slider']").count(), n_audio)
                # Filter change must not reset the swing the user dialled in.
                self.assertEqual(page.locator(".fl-rack-swing-lbl").inner_text().strip(), "Swing 37%", "swing label must survive a group-filter rebuild")

                sel.select_option("MIDI / Synth")
                page.wait_for_timeout(150)
                self.assertEqual(rows(), n_midi)

                sel.select_option("All")
                page.wait_for_timeout(150)
                self.assertEqual(rows(), n_all, "'All' must restore the full channel list")
            finally:
                browser.close()


    # ── Wave 41 (Milestone 7): PT insert gap, Ableton Main header, Scan footer, GB deck, zero clipped buttons ──
    def test_pt_mix_inserts_hug_content_and_unity_line_is_flat(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_emulator_page(p)
            try:
                page.evaluate("() => { HX.emulator.set('pt', { silent: true }); HX.setView('mixer'); }")
                page.wait_for_timeout(400)
                res = page.evaluate("""() => [...document.querySelectorAll('.view-mixer .strip')].filter(st => st.getBoundingClientRect().width > 0).map(st => {
                    const ins = st.querySelector('.s-ins');
                    const kids = ins ? [...ins.children].filter(c => c.getBoundingClientRect().height > 0) : [];
                    const last = kids[kids.length - 1];
                    const zero = [...st.querySelectorAll('.scale *')].find(e => !e.children.length && e.textContent.trim() === '0');
                    return {
                        name: (st.querySelector('.s-name') || {}).textContent || '?',
                        gap: ins && last ? Math.round(ins.getBoundingClientRect().bottom - last.getBoundingClientRect().bottom) : null,
                        zero: zero ? Math.round(zero.getBoundingClientRect().top) : null,
                    };
                })""")
                self.assertGreaterEqual(len(res), 8, f"expected the demo's tracks + returns + master in the PT Mix window: {res}")
                for r in res:
                    self.assertIsNotNone(r["gap"], r)
                    self.assertLessEqual(r["gap"], 8, f"dead band under PT inserts (was ~60px): {r}")
                zeros = {r["zero"] for r in res if r["zero"] is not None}
                self.assertGreaterEqual(len([r for r in res if r["zero"] is not None]), 8, f"0 dB scale mark missing on strips: {res}")
                self.assertLessEqual(max(zeros) - min(zeros), 1, f"0 dB unity line must be ruler-flat across strips: {res}")
            finally:
                browser.close()

    def test_ableton_session_main_header_is_uncrowded(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_emulator_page(p)
            try:
                page.evaluate("() => { HX.emulator.set('ableton', { silent: true }); HX.setView('session'); }")
                page.wait_for_timeout(400)
                res = page.evaluate("""() => {
                    const h = document.querySelector('#viewSession .col-h-scenes');
                    if (!h) return null;
                    const hr = h.getBoundingClientRect();
                    const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).display !== 'none'; };
                    const parts = [h.querySelector('.col-h-scenes-lbl'), ...h.querySelectorAll('.sg-qbar > *:not(.sg-scene-nav), .sg-scene-nav button')]
                        .filter(e => e && vis(e)).map(e => { const r = e.getBoundingClientRect(); return { t: e.textContent.trim().slice(0, 12), l: r.left, r: r.right, top: r.top, b: r.bottom }; });
                    return { hr: { l: hr.left, r: hr.right, top: hr.top, b: hr.bottom }, parts };
                }""")
                self.assertIsNotNone(res, "Ableton Session scene header missing")
                labels = [x["t"] for x in res["parts"]]
                self.assertIn("Main", labels, res)
                parts = sorted(res["parts"], key=lambda x: x["l"])
                self.assertEqual(parts[0]["t"], "Main", f"'Main' must lead the column header: {labels}")
                for a, b in zip(parts, parts[1:]):
                    self.assertLessEqual(a["r"], b["l"] + 0.5, f"header items overlap: {a} / {b}")
                for x in parts:
                    self.assertGreaterEqual(x["l"], res["hr"]["l"] - 0.5, x)
                    self.assertLessEqual(x["r"], res["hr"]["r"] + 0.5, f"header item spills out of the column: {x}")
            finally:
                browser.close()

    def test_scan_daw_projects_footer_fully_visible_and_row_sized(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_emulator_page(p)
            try:
                for emu, view in (("default", "arrange"), ("ableton", "mixer"), ("logic", "arrange")):
                    page.evaluate("([e, v]) => { HX.emulator.set(e, { silent: true }); HX.setView(v); }", [emu, view])
                    page.wait_for_timeout(300)
                    res = page.evaluate("""() => {
                        const b = document.getElementById('btnScanDawProjects');
                        const browser = b && b.closest('#browser');
                        const list = browser && browser.querySelector('.br-cats');
                        if (!b || !browser || !list || !b.getBoundingClientRect().height || !list.getBoundingClientRect().height) return null;
                        list.scrollTop = 0;
                        const br = b.getBoundingClientRect(), lr = list.getBoundingClientRect(), pr = browser.getBoundingClientRect();
                        const row = [...list.querySelectorAll('.br-cat')].find(e => e !== b && e.tagName !== 'BUTTON' && e.getBoundingClientRect().height > 0);
                        return { top: br.top, bottom: br.bottom, lt: lr.top, lb: lr.bottom, pt: pr.top, pb: pr.bottom,
                                 fs: parseFloat(getComputedStyle(b).fontSize), rowFs: row ? parseFloat(getComputedStyle(row).fontSize) : null };
                    }""")
                    if res is None:
                        continue  # browser collapsed in this layout's default workspace
                    self.assertGreaterEqual(res["top"], res["pt"] - 0.5, f"{emu}: Scan DAW Projects clipped at top: {res}")
                    self.assertLessEqual(res["bottom"], res["pb"] + 0.5, f"{emu}: Scan DAW Projects clipped at browser bottom edge: {res}")
                    self.assertGreaterEqual(res["top"], res["lb"] - 1.0, f"{emu}: Scan DAW Projects overlaps .br-cats rows: {res}")
                    if res["rowFs"]:
                        self.assertLessEqual(abs(res["fs"] - res["rowFs"]), 0.6, f"{emu}: Scan row must match category row type size: {res}")
            finally:
                browser.close()

    def test_gb_smart_controls_deck_header_is_one_type_scale(self) -> None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, page = self._open_emulator_page(p)
            try:
                page.evaluate("""() => {
                    HX.emulator.set('gb', { silent: true }); HX.setView('arrange');
                    const app = document.getElementById('app');
                    if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
                    if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
                    const db = document.querySelector('#devices [data-b="devices"]'); if (db) db.click();
                }""")
                page.wait_for_timeout(350)
                res = page.evaluate("""() => {
                    const head = document.querySelector('#devices .dev-head');
                    if (!head || !head.getBoundingClientRect().height) return null;
                    const fs = (e) => e ? parseFloat(getComputedStyle(e).fontSize) : null;
                    const seg = [...head.querySelectorAll('.seg button')].filter(b => b.getBoundingClientRect().width > 0);
                    const pills = [...head.querySelectorAll('.emu-gb-scope-pill button, .emu-gb-deck-tabs button')].filter(b => b.getBoundingClientRect().width > 0);
                    return { panel: (document.getElementById('devices').dataset || {}).emuPanel, title: fs(head.querySelector('.t')),
                             seg: seg.map(b => [b.textContent.trim(), fs(b), Math.round(b.getBoundingClientRect().height)]),
                             pills: pills.map(b => [b.textContent.trim(), fs(b), Math.round(b.getBoundingClientRect().height)]) };
                }""")
                self.assertIsNotNone(res, "GB Smart Controls deck did not open")
                self.assertEqual(res["panel"], "smart-controls", res)
                self.assertLessEqual(res["title"], 14.0, f"deck title must sit on the deck scale: {res}")
                self.assertIn("Smart Controls", [s[0] for s in res["seg"]], res)
                ref = {(round(f, 1), h) for _, f, h in res["pills"]}
                for name, f, h in res["seg"]:
                    self.assertIn((round(f, 1), h), ref, f"'{name}' must match the Track | Master capsule style: {res}")
            finally:
                browser.close()

    def test_all_emulators_zero_clipped_button_text(self) -> None:
        from playwright.sync_api import sync_playwright

        scan = """() => {
            const vis = (el) => {
                for (let n = el; n && n !== document.body; n = n.parentElement) {
                    const cs = getComputedStyle(n);
                    if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden) return false;
                }
                const r = el.getBoundingClientRect();
                return r.width > 0.5 && r.height > 0.5 && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
            };
            const v = HX.S.ui.view;
            const root = document.getElementById('view' + v.charAt(0).toUpperCase() + v.slice(1));
            const bad = []; let n = 0;
            for (const b of (root ? root.querySelectorAll('button') : [])) {
                if (!vis(b)) continue;
                const t = (b.textContent || '').trim();
                if (!t) continue;
                n++;
                if (b.scrollWidth > b.clientWidth + 2) bad.push(`"${t.slice(0, 20)}" sw=${b.scrollWidth} cw=${b.clientWidth}`);
            }
            return { n, bad };
        }"""
        with sync_playwright() as p:
            browser, page = self._open_emulator_page(p)
            try:
                offenders = []
                for emu in EMULATORS:
                    for view in ("arrange", "mixer", "session"):
                        if emu == "gb" and view == "mixer":
                            continue
                        page.evaluate("([e, v]) => { HX.emulator.set(e, { silent: true }); HX.setView(v); if (HX.reflowToolbars) HX.reflowToolbars(); }", [emu, view])
                        page.wait_for_timeout(220)
                        res = page.evaluate(scan)
                        self.assertGreater(res["n"], 3, f"{emu}/{view}: too few labelled buttons scanned: {res}")
                        offenders += [f"{emu}/{view}: {b}" for b in res["bad"]]
                self.assertFalse(offenders, "clipped button text:\n  " + "\n  ".join(offenders))
            finally:
                browser.close()


    # ── One unified HypnoDAW app bar above every layout ──
    _APPBAR_AUDIT_JS = r"""([emu, OWN, CORE]) => {
        const vw = innerWidth;
        const shown = (el) => {
            if (!el) return false;
            for (let n = el; n && n !== document.body; n = n.parentElement) {
                const cs = getComputedStyle(n);
                if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden) return false;
            }
            const r = el.getBoundingClientRect();
            return r.width > 0.5 && r.height > 0.5;
        };
        const nm = (el) => el.id ? '#' + el.id : (el.tagName.toLowerCase() + '.' + String(el.className || '').split(' ')[0] + ' "' + (el.textContent || '').trim().slice(0, 14) + '"');
        const issues = [];
        const nav = document.getElementById('appNav');
        const tb = document.getElementById('emulatorToolbar');
        const nr = nav.getBoundingClientRect();
        if (!shown(tb)) issues.push('layout control bar hidden');
        else if (tb.getBoundingClientRect().top < nr.bottom - 1) issues.push('layout control bar is not below the app bar');
        const views = emu === 'gb' ? ['arrange', 'review', 'dj', 'looper', 'remix'] : ['arrange', 'session', 'mixer', 'review', 'dj', 'looper', 'remix'];
        const reach = {};
        for (const v of views) {
            const tab = document.querySelector('#emuViewTabs button[data-view="' + v + '"]');
            const ownSel = (OWN[emu] || {})[v];
            const ownBtn = ownSel ? document.querySelector(ownSel) : null;
            const got = [];
            if (shown(tab)) got.push('tab');
            if (shown(ownBtn)) got.push(ownSel);
            if (got.length !== 1) issues.push(v + ' reachable ' + got.length + 'x: ' + got.join(', '));
            reach[v] = got[0] === 'tab' ? '#emuViewTabs button[data-view="' + v + '"]' : (got[0] || null);
        }
        for (const id of CORE) {
            const b = document.getElementById(id);
            if (!shown(b) || b.closest('.hx-more-pop')) { issues.push(id + ' not on the app bar'); continue; }
            const r = b.getBoundingClientRect();
            if (r.left < -1 || r.right > vw + 1) issues.push(id + ' off screen');
            if (b.scrollWidth > b.clientWidth + 2) issues.push(id + ' text clipped');
            const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
            if (!hit || !(hit === b || b.contains(hit))) issues.push(id + ' covered by ' + (hit ? nm(hit) : 'nothing'));
        }
        for (const id of ['btnQuickSave', 'btnQuickExport']) if (shown(document.getElementById(id))) issues.push(id + ' repeats File menu');
        // every visible control on both bars: on one row, on screen, never laid over another
        const ctrls = [];
        for (const bar of [nav, tb]) {
            for (const b of bar.querySelectorAll('button, a, select, input')) {
                if (b.closest('.hx-more-pop, .top-pop') || !shown(b)) continue;
                ctrls.push([b, b.getBoundingClientRect(), bar === nav]);
            }
        }
        for (const [b, r, onNav] of ctrls) {
            if (r.left < -1 || r.right > vw + 1) issues.push(nm(b) + ' off screen');
            if (onNav && (r.top < nr.top - 1 || r.bottom > nr.bottom + 1)) issues.push(nm(b) + ' wraps off the app bar row');
        }
        for (let i = 0; i < ctrls.length; i++) {
            for (let j = i + 1; j < ctrls.length; j++) {
                const [a, ar] = ctrls[i]; const [b, br] = ctrls[j];
                if (a.contains(b) || b.contains(a)) continue;
                const ox = Math.min(ar.right, br.right) - Math.max(ar.left, br.left);
                const oy = Math.min(ar.bottom, br.bottom) - Math.max(ar.top, br.top);
                if (ox > 2 && oy > 2) issues.push(nm(a) + ' overlaps ' + nm(b));
            }
        }
        if (nav.scrollWidth > nav.clientWidth + 1) issues.push('app bar scrolls sideways');
        return { issues, reach, h: Math.round(nr.height) };
    }"""

    def _launch(self, p, engine: str):
        launcher = getattr(p, engine)
        try:
            return launcher.launch(headless=True)
        except Exception as exc:
            if engine == "chromium" or os.environ.get("HX_BROWSER_JOB") == "1":
                raise
            print(f"[emulator-appbar] skipping unavailable local engine {engine}: {exc}")
            return None

    @staticmethod
    def _boot(page, port: int) -> None:
        page.goto(f"http://127.0.0.1:{port}/index.html", wait_until="load", timeout=20000)
        page.wait_for_function("() => window.HX && HX.emulator && HX.layoutMode && HX.setView", timeout=15000)
        page.wait_for_timeout(250)

    def test_unified_appbar_above_every_layout_no_duplicates_and_every_view_one_click(self) -> None:
        from playwright.sync_api import sync_playwright

        ran = []
        with sync_playwright() as p:
            for engine in _ui_engines():
                browser = self._launch(p, engine)
                if browser is None:
                    continue
                ran.append(engine)
                try:
                    for vw, vh in APPBAR_VIEWPORTS:
                        ctx = browser.new_context(viewport={"width": vw, "height": vh})
                        ctx.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}")
                        page = ctx.new_page()
                        errors: list[str] = []
                        page.on("pageerror", lambda e: errors.append(str(e)))
                        self._boot(page, self.port)
                        for mode in ("advanced", "simple"):
                            for emu in LAYOUTS:
                                label = f"{engine}|{vw}x{vh}|{mode}|{emu}"
                                page.evaluate("([e, m]) => { HX.layoutMode.set(m, { silent: true }); HX.emulator.set(e, { silent: true }); HX.setView('arrange'); document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(x => x.remove()); }", [emu, mode])
                                page.wait_for_timeout(120)
                                res = page.evaluate(self._APPBAR_AUDIT_JS, [emu, OWN_VIEW_SWITCHES, list(APPBAR_CORE_IDS)])
                                self.assertEqual(res["issues"], [], f"{label}: app bar defects {res}")
                                self.assertLessEqual(res["h"], 48, f"{label}: app bar is not a single row: {res}")
                                if mode == "simple":
                                    continue
                                # every view switches with one click on its single control
                                for view in (GB_VIEWS if emu == "gb" else ALL_VIEWS):
                                    sel = res["reach"][view]
                                    start = "review" if view == "arrange" else "arrange"
                                    page.evaluate("(v) => HX.setView(v)", start)
                                    page.wait_for_timeout(40)
                                    page.click(sel, timeout=CLICK_MS)
                                    page.wait_for_timeout(60)
                                    got = page.evaluate("() => HX.S.ui.view")
                                    self.assertEqual(got, view, f"{label}: {sel} must switch to {view}")
                                page.evaluate("() => HX.setView('arrange')")
                                # Create / View / Options open from the app bar's More folder, on screen
                                if vw == 1024:
                                    for wrap_id, btn_id, pop_id in (("createMenuWrap", "btnCreateMenu", "createPop"), ("viewMenuWrap", "btnViewMenu", "viewPop"), ("optionsMenuWrap", "btnOptionsMenu", "optionsPop")):
                                        page.click("#appNav .hx-more-btn", timeout=CLICK_MS)
                                        page.wait_for_timeout(60)
                                        self.assertTrue(page.evaluate("(id) => !!document.getElementById(id).closest('#appNav .hx-more-pop')", wrap_id), f"{label}: {wrap_id} must be in More")
                                        page.click(f"#{btn_id}", timeout=CLICK_MS)
                                        page.wait_for_timeout(80)
                                        pop = page.evaluate("""(id) => { const p = document.getElementById(id); const r = p.getBoundingClientRect();
                                            return { open: !p.hidden && r.width > 20 && r.height > 20, onScreen: r.left >= 0 && r.right <= innerWidth + 1 && r.top >= 0 && r.bottom <= innerHeight + 1 }; }""", pop_id)
                                        self.assertEqual(pop, {"open": True, "onScreen": True}, f"{label}: More -> {btn_id} must open {pop_id} on screen")
                                        page.keyboard.press("Escape")
                                        page.evaluate("() => document.body.click()")
                                        page.wait_for_timeout(40)
                        # back in HypnoDAW Native, the menus return next to File / Edit and the layout-only bar parts go away
                        page.evaluate("() => { HX.emulator.set('default', { silent: true }); HX.layoutMode.set('advanced', { silent: true }); }")
                        page.wait_for_timeout(120)
                        native = page.evaluate("""() => ({
                            menusHome: ['createMenuWrap', 'viewMenuWrap', 'optionsMenuWrap'].every(id => document.getElementById(id).parentElement.id === 'appbarActions'),
                            order: Array.from(document.getElementById('appbarActions').children).map(c => c.id).filter(Boolean).slice(0, 9).join(','),
                            tabsShown: getComputedStyle(document.getElementById('emuViewTabs')).display !== 'none',
                            owned: document.querySelectorAll('#emuViewTabs [data-emu-owned]').length,
                            pinned: document.getElementById('assistantMenuWrap').dataset.pin || '',
                        })""")
                        self.assertEqual(native["menusHome"], True, f"{engine}|{vw}: Native must get its menus back: {native}")
                        self.assertEqual(native["order"], "btnSettings,fileMenuWrap,editMenuWrap,createMenuWrap,viewMenuWrap,emulatorMenuWrap,toolsMenuWrap,optionsMenuWrap,helpMenuWrap", f"{engine}|{vw}: Native menu order {native}")
                        self.assertFalse(native["tabsShown"], f"{engine}|{vw}: layout view tabs must hide in Native")
                        self.assertEqual((native["owned"], native["pinned"]), (0, ""), f"{engine}|{vw}: {native}")
                        self.assertEqual(errors, [], f"{engine}|{vw}x{vh}: page errors {errors[:3]}")
                        ctx.close()
                finally:
                    browser.close()
        self.assertIn("chromium", ran)

    def test_switching_to_a_layout_preset_matches_reloading_with_it_saved(self) -> None:
        """Native -> preset must leave the exact same panels as a reload with that preset saved (Simple and Advanced)."""
        from playwright.sync_api import sync_playwright

        panels_js = """() => {
            const a = document.getElementById('app');
            return { library: !a.classList.contains('browser-min'), devices: !a.classList.contains('bottom-min'),
                     assistant: !a.classList.contains('dock-min'), logicInspector: a.classList.contains('logic-inspector-open'),
                     emulator: HX.emulator.get(), mode: HX.layoutMode.get() };
        }"""
        ran = []
        with sync_playwright() as p:
            for engine in _ui_engines():
                browser = self._launch(p, engine)
                if browser is None:
                    continue
                ran.append(engine)
                try:
                    for mode in ("simple", "advanced"):
                        for emu in LAYOUTS:
                            label = f"{engine}|{mode}|{emu}"
                            ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                            ctx.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); localStorage.setItem('hx.view', 'arrange'); } catch (e) {}")
                            page = ctx.new_page()
                            self._boot(page, self.port)
                            page.evaluate("(m) => { HX.emulator.set('default', { silent: true }); HX.layoutMode.set(m, { silent: true, forcePanels: true }); }", mode)
                            page.wait_for_timeout(100)
                            page.evaluate("(e) => HX.emulator.set(e, { silent: true })", emu)
                            page.wait_for_timeout(200)
                            switched = page.evaluate(panels_js)
                            self._boot(page, self.port)
                            page.wait_for_timeout(200)
                            reloaded = page.evaluate(panels_js)
                            self.assertEqual(switched, reloaded, f"{label}: switching vs reloading left different panels")
                            self.assertEqual((reloaded["emulator"], reloaded["mode"]), (emu, mode), label)
                            if mode == "simple":
                                self.assertEqual((reloaded["library"], reloaded["devices"], reloaded["assistant"]), (False, False, True),
                                                 f"{label}: Simple Mode keeps Library + Devices folded and the Assistant open: {reloaded}")
                            else:
                                self.assertFalse(reloaded["assistant"], f"{label}: Advanced layouts start with the Assistant folded: {reloaded}")
                            self.assertEqual(reloaded["logicInspector"], emu == "logic", f"{label}: {reloaded}")
                            # Simple -> Advanced with the preset on opens the preset's own panels, as a reload in Advanced does
                            if mode == "simple":
                                page.evaluate("() => HX.layoutMode.set('advanced', { silent: true })")
                                page.wait_for_timeout(120)
                                to_adv = page.evaluate(panels_js)
                                self._boot(page, self.port)
                                page.wait_for_timeout(200)
                                adv_reload = page.evaluate(panels_js)
                                self.assertEqual(
                                    {k: to_adv[k] for k in ("library", "devices", "assistant")},
                                    {k: adv_reload[k] for k in ("library", "devices", "assistant")},
                                    f"{label}: Simple -> Advanced vs reload in Advanced",
                                )
                            ctx.close()
                finally:
                    browser.close()
        self.assertIn("chromium", ran)

    # ── Theme / Zoom popovers inside every layout (W5-L9) ──
    _POP_JS = r"""([popId, anchorSel]) => {
        const p = document.getElementById(popId);
        const a = document.querySelector(anchorSel);
        if (!p) return { exists: false };
        const r = p.getBoundingClientRect();
        const ar = a ? a.getBoundingClientRect() : null;
        const note = p.querySelector('[data-theme-layout-note]');
        const nr = note && !note.hidden ? note.getBoundingClientRect() : null;
        const coversAnchor = !!(ar && ar.width > 0 && Math.min(r.right, ar.right) - Math.max(r.left, ar.left) > 1
            && Math.min(r.bottom, ar.bottom) - Math.max(r.top, ar.top) > 1);
        return {
            exists: true, open: !p.hidden && r.width > 40 && r.height > 40,
            onScreen: r.left >= -0.5 && r.top >= -0.5 && r.right <= innerWidth + 0.5 && r.bottom <= innerHeight + 0.5,
            coversAnchor, expanded: a ? a.getAttribute('aria-expanded') : null,
            note: note ? { shown: !note.hidden && !!nr && nr.height > 4, text: (note.textContent || '').replace(/\s+/g, ' ').trim(),
                           inside: !!nr && nr.top >= r.top - 0.5 && nr.bottom <= r.bottom + 0.5 && nr.right <= innerWidth + 0.5,
                           clipped: !!nr && note.scrollWidth > note.clientWidth + 2 } : null,
            locked: Array.from(p.querySelectorAll('[data-theme-layout-locked]')).map(x => x.dataset.layoutLocked || ''),
            rect: [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)],
        };
    }"""
    @classmethod
    def _wait_popover_on_screen(cls, page, pop_id: str, anchor_sel: str, timeout: int = 3000) -> None:
        """After a window resize, wait until the page has handled it and the popover is back on screen. A fixed
        200 ms wait failed on a busy CI runner: WebKit had not yet run the resize handler, so the popover still sat
        where it was for the old, wider window. The test's assertion afterwards still decides; this only stops it
        looking too early (a popover that never comes back on screen still fails, 3 s later)."""
        from playwright.sync_api import TimeoutError as PlaywrightTimeout

        try:
            page.wait_for_function("(a) => { const r = (" + cls._POP_JS + ")(a); return r.open && r.onScreen; }",
                                   arg=[pop_id, anchor_sel], timeout=timeout)
        except PlaywrightTimeout:
            pass

    _LAYOUT_NAMES = {"ableton": "Ableton Live", "logic": "Logic-style", "pt": "PT-style", "gb": "GB-style", "fl": "FL-style", "reaper": "REAPER"}

    def _new_page(self, browser, vw: int, vh: int, extra_init: str = ""):
        ctx = browser.new_context(viewport={"width": vw, "height": vh})
        ctx.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); " + extra_init + " } catch (e) {}")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        self._boot(page, self.port)
        return ctx, page, errors

    @staticmethod
    def _open_zoom(page, emu: str):
        """Open the Zoom popover the way a user would; return the selector of the button it opens next to (None when
        this layout / mode has no Zoom button on screen). HypnoDAW Native folds Zoom into its top bar's More menu."""
        if emu != "default":
            page.click("#emuBtnZoom", timeout=CLICK_MS)
            return "#emuBtnZoom"
        where = page.evaluate("""() => { const b = document.getElementById('btnZoom');
            if (b.getClientRects().length && b.getBoundingClientRect().width > 0) return 'bar';
            const wrap = b.closest('.hx-more-wrap'); const more = wrap && wrap.querySelector('.hx-more-btn');
            if (more && more.getClientRects().length) { document.querySelectorAll('[data-test-more]').forEach(x => x.removeAttribute('data-test-more')); more.setAttribute('data-test-more', '1'); return 'more'; }
            return ''; }""")
        if where == "bar":
            page.click("#btnZoom", timeout=CLICK_MS)
            return "#btnZoom"
        if where == "more":
            page.click("[data-test-more]", timeout=CLICK_MS)
            page.wait_for_timeout(60)
            page.click("#btnZoom", timeout=CLICK_MS)
            return "[data-test-more]"
        return None

    def test_theme_popover_explains_layout_colors_and_popovers_stay_on_screen(self) -> None:
        """Inside a DAW layout, the Theme popover says why Theme / Accent look unchanged; Theme and Zoom stay on
        screen at 1024x768-1920x1080, never cover their button, and close on Escape and on any outside click."""
        from playwright.sync_api import sync_playwright

        ran = []
        with sync_playwright() as p:
            for engine in _ui_engines():
                browser = self._launch(p, engine)
                if browser is None:
                    continue
                ran.append(engine)
                try:
                    for vw, vh in ((1024, 768), (1280, 800), (1920, 1080)):
                        ctx, page, errors = self._new_page(browser, vw, vh)
                        for emu in EMULATORS:
                            label = f"{engine}|{vw}x{vh}|{emu}"
                            page.evaluate("(e) => { HX.layoutMode.set('advanced', { silent: true }); HX.emulator.set(e, { silent: true }); HX.setView('arrange'); document.querySelectorAll('.tour-offer, .tour-nudge, .toast').forEach(x => x.remove()); }", emu)
                            page.wait_for_timeout(120)
                            theme_btn = "#btnTheme" if emu == "default" else "#emuBtnTheme"
                            bg_before = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--bg1').trim()")

                            page.click(theme_btn, timeout=CLICK_MS)
                            page.wait_for_timeout(120)
                            res = page.evaluate(self._POP_JS, ["themePopover", theme_btn])
                            self.assertTrue(res["open"] and res["onScreen"], f"{label}: theme popover must open fully on screen: {res}")
                            self.assertFalse(res["coversAnchor"], f"{label}: theme popover covers its own button: {res}")
                            self.assertEqual(res["expanded"], "true", label)
                            if emu == "default":
                                self.assertFalse(res["note"]["shown"], f"{label}: no layout note in HypnoDAW Native: {res}")
                                self.assertEqual(res["locked"], ["", ""], label)
                            else:
                                note = res["note"]
                                self.assertTrue(note["shown"] and note["inside"] and not note["clipped"], f"{label}: layout note must be fully visible: {res}")
                                for needle in (self._LAYOUT_NAMES[emu], "HypnoDAW Native", "UI Density"):
                                    self.assertIn(needle, note["text"], f"{label}: note text {note['text']!r}")
                                self.assertEqual(res["locked"], [emu, emu], f"{label}: Theme list and Accent swatches must be marked as layout-locked")
                                # UI Density really does apply inside a layout
                                page.click("#themePopover [data-density-pick='compact']", timeout=CLICK_MS)
                                page.wait_for_timeout(60)
                                dens = page.evaluate("() => [document.documentElement.dataset.density || '', getComputedStyle(document.documentElement).getPropertyValue('--s4').trim()]")
                                self.assertEqual(dens, ["compact", "9px"], f"{label}: density must apply inside the layout")
                                page.click("#themePopover [data-density-pick='default']", timeout=CLICK_MS)
                                page.wait_for_timeout(40)
                                self.assertEqual(page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--bg1').trim()"), bg_before, label)
                            page.keyboard.press("Escape")
                            page.wait_for_timeout(60)
                            closed = page.evaluate("(sel) => [document.getElementById('themePopover').hidden, document.querySelector(sel).getAttribute('aria-expanded')]", theme_btn)
                            self.assertEqual(closed, [True, "false"], f"{label}: Escape must close the theme popover")

                            # a click on an app bar menu button (which stops its click from bubbling) still closes it,
                            # and only one menu is ever open
                            page.click(theme_btn, timeout=CLICK_MS)
                            page.wait_for_timeout(80)
                            page.click("#btnHelpMenu", timeout=CLICK_MS)
                            page.wait_for_timeout(80)
                            both = page.evaluate("() => [document.getElementById('themePopover').hidden, document.getElementById('helpPop') ? document.getElementById('helpPop').hidden : null]")
                            self.assertTrue(both[0], f"{label}: theme popover must close when another menu opens: {both}")
                            page.keyboard.press("Escape")
                            page.evaluate("() => document.body.click()")
                            page.wait_for_timeout(40)

                            # Zoom popover
                            zoom_btn = self._open_zoom(page, emu)
                            self.assertIsNotNone(zoom_btn, f"{label}: no Zoom button")
                            page.wait_for_timeout(120)
                            zres = page.evaluate(self._POP_JS, ["zoomPopover", zoom_btn])
                            self.assertTrue(zres["open"] and zres["onScreen"], f"{label}: zoom popover must open fully on screen: {zres}")
                            self.assertFalse(zres["coversAnchor"], f"{label}: zoom popover covers its own button: {zres}")
                            page.keyboard.press("Escape")
                            page.wait_for_timeout(60)
                            self.assertTrue(page.evaluate("() => document.getElementById('zoomPopover').hidden"), f"{label}: Escape must close zoom")
                            self.assertEqual(page.evaluate("() => document.querySelectorAll('.hx-more-pop:not([hidden])').length"), 0, f"{label}: a More folder stayed open")
                            self._open_zoom(page, emu)
                            page.wait_for_timeout(80)
                            page.click("#btnEmulatorMenu", timeout=CLICK_MS)
                            page.wait_for_timeout(80)
                            zl = page.evaluate("() => [document.getElementById('zoomPopover').hidden, document.getElementById('emulatorPop').hidden]")
                            self.assertEqual(zl, [True, False], f"{label}: opening Layout must close Zoom (one menu at a time)")
                            # opening Theme while the Layout menu is open closes the Layout menu
                            page.click(theme_btn, timeout=CLICK_MS)
                            page.wait_for_timeout(80)
                            tl = page.evaluate("() => [document.getElementById('themePopover').hidden, document.getElementById('emulatorPop').hidden]")
                            self.assertEqual(tl, [False, True], f"{label}: opening Theme must close the Layout menu")
                            page.evaluate("() => document.body.click()")
                            page.wait_for_timeout(60)
                            self.assertTrue(page.evaluate("() => document.getElementById('themePopover').hidden"), f"{label}: outside click must close Theme")
                        # shrinking the window keeps an open popover on screen
                        page.evaluate("() => HX.emulator.set('ableton', { silent: true })")
                        page.wait_for_timeout(100)
                        page.click("#emuBtnTheme", timeout=CLICK_MS)
                        page.wait_for_timeout(80)
                        page.set_viewport_size({"width": 1024, "height": 640})
                        self._wait_popover_on_screen(page, "themePopover", "#emuBtnTheme")
                        res = page.evaluate(self._POP_JS, ["themePopover", "#emuBtnTheme"])
                        self.assertTrue(res["open"] and res["onScreen"], f"{engine}|resize to 1024x640: {res}")
                        self.assertEqual(errors, [], f"{engine}|{vw}x{vh}: page errors {errors[:3]}")
                        ctx.close()
                finally:
                    browser.close()
        self.assertIn("chromium", ran)

    def test_theme_and_accent_picked_inside_a_layout_show_when_back_in_native(self) -> None:
        from playwright.sync_api import sync_playwright

        css_js = "() => { const cs = getComputedStyle(document.documentElement); return [cs.getPropertyValue('--bg1').trim(), cs.getPropertyValue('--acc').trim(), document.documentElement.dataset.theme, document.documentElement.dataset.scheme]; }"
        ran = []
        with sync_playwright() as p:
            for engine in _ui_engines():
                browser = self._launch(p, engine)
                if browser is None:
                    continue
                ran.append(engine)
                try:
                    ctx, page, errors = self._new_page(browser, 1280, 800)
                    page.evaluate("() => { HX.emulator.set('default', { silent: true }); HX.layoutMode.set('advanced', { silent: true }); HX.themes.setTheme('dark'); HX.themes.setScheme('amber'); }")
                    native_dark = page.evaluate(css_js)
                    for emu in LAYOUTS:
                        label = f"{engine}|{emu}"
                        page.evaluate("(e) => { HX.themes.setTheme('dark'); HX.themes.setScheme('amber'); HX.emulator.set(e, { silent: true }); document.querySelectorAll('.toast').forEach(x => x.remove()); }", emu)
                        page.wait_for_timeout(100)
                        layout_css = page.evaluate(css_js)
                        page.click("#emuBtnTheme", timeout=CLICK_MS)
                        page.wait_for_timeout(80)
                        page.click("#themePopover [data-theme-pick='light']", timeout=CLICK_MS)
                        page.click("#themePopover [data-scheme-pick='violet']", timeout=CLICK_MS)
                        page.wait_for_timeout(60)
                        after = page.evaluate(css_js)
                        self.assertEqual(after[:2], layout_css[:2], f"{label}: the layout keeps its own colors and accent")
                        self.assertEqual(after[2:], ["light", "violet"], f"{label}: the picks are still saved")
                        # the note's own button switches to HypnoDAW Native and the picks show at once
                        page.click("#themePopover [data-theme-use-native]", timeout=CLICK_MS)
                        page.wait_for_timeout(200)
                        native = page.evaluate(css_js)
                        self.assertEqual(page.evaluate("() => HX.emulator.get()"), "default", label)
                        self.assertEqual(native[2:], ["light", "violet"], f"{label}: Native must show the theme/accent picked inside the layout: {native}")
                        self.assertNotEqual(native[0], native_dark[0], f"{label}: Light theme colors must apply in Native")
                        res = page.evaluate(self._POP_JS, ["themePopover", "#btnTheme"])
                        self.assertTrue(res["open"] and res["onScreen"] and not res["note"]["shown"], f"{label}: popover stays open next to Native's Theme button, without the note: {res}")
                        self.assertEqual(res["expanded"], "true", label)
                        self.assertFalse(res["coversAnchor"], label)
                        page.keyboard.press("Escape")
                        page.wait_for_timeout(40)
                        # a reload keeps it
                        self._boot(page, self.port)
                        self.assertEqual(page.evaluate(css_js)[2:], ["light", "violet"], f"{label}: picks survive reload")
                    self.assertEqual(errors, [], f"{engine}: page errors {errors[:3]}")
                    ctx.close()
                finally:
                    browser.close()
        self.assertIn("chromium", ran)

    _LEAK_INIT = r"""
        (() => {
            const c = window.__hxLeak = { doc: 0, win: 0, ro: 0, mo: 0, io: 0 };
            const add = EventTarget.prototype.addEventListener;
            const rem = EventTarget.prototype.removeEventListener;
            EventTarget.prototype.addEventListener = function (t, f, o) {
                if (this === document) c.doc++; else if (this === window) c.win++;
                return add.call(this, t, f, o);
            };
            EventTarget.prototype.removeEventListener = function (t, f, o) {
                if (this === document) c.doc--; else if (this === window) c.win--;
                return rem.call(this, t, f, o);
            };
            for (const [name, key] of [['ResizeObserver', 'ro'], ['MutationObserver', 'mo'], ['IntersectionObserver', 'io']]) {
                const Orig = window[name];
                if (typeof Orig !== 'function') continue;
                window[name] = class extends Orig {
                    constructor(cb, opts) { super(cb, opts); this.__on = false; }
                    observe(...a) { if (!this.__on) { this.__on = true; c[key]++; } return super.observe(...a); }
                    disconnect() { if (this.__on) { this.__on = false; c[key]--; } return super.disconnect(); }
                };
            }
        })();
    """

    def test_rapid_layout_switching_and_simple_advanced_toggles_leak_nothing(self) -> None:
        """Cycling all 6 layouts + Native, toggling Simple <-> Advanced in each, and opening the Theme / Zoom popovers
        adds no DOM nodes, document/window listeners or live observers after the first round."""
        from playwright.sync_api import sync_playwright

        panels_js = """() => { const a = document.getElementById('app');
            return [!a.classList.contains('browser-min'), !a.classList.contains('bottom-min'), !a.classList.contains('dock-min')]; }"""
        # the single hover tooltip (.hx-tooltip) is built lazily the first time a hover lasts long enough, so it is
        # counted on its own: there must never be more than one
        snap_js = """() => ({ nodes: Array.from(document.getElementsByTagName('*')).filter(e => !e.closest('.hx-tooltip')).length,
            tooltips: document.querySelectorAll('.hx-tooltip').length, toolbars: document.querySelectorAll('#emulatorToolbar').length,
            pops: document.querySelectorAll('#themePopover, #zoomPopover').length, notes: document.querySelectorAll('[data-theme-layout-note]').length,
            dupIds: (() => { const c = {}; document.querySelectorAll('[id]').forEach(e => { c[e.id] = (c[e.id] || 0) + 1; }); return Object.keys(c).filter(k => c[k] > 1); })(),
            ...window.__hxLeak })"""
        ran = []
        with sync_playwright() as p:
            for engine in _ui_engines():
                browser = self._launch(p, engine)
                if browser is None:
                    continue
                ran.append(engine)
                try:
                    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
                    ctx.add_init_script(self._LEAK_INIT)
                    ctx.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); localStorage.setItem('hx.view', 'arrange'); } catch (e) {}")
                    page = ctx.new_page()
                    errors: list[str] = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    self._boot(page, self.port)
                    snaps = []
                    for rnd in range(3):
                        for emu in LAYOUTS + ("default",):
                            for mode in ("simple", "advanced"):
                                label = f"{engine}|round {rnd}|{emu}|{mode}"
                                page.evaluate("([e, m]) => { HX.emulator.set(e, { silent: true }); HX.layoutMode.set(m, { silent: true }); }", [emu, mode])
                                page.wait_for_timeout(25)
                                got = page.evaluate(panels_js)
                                if mode == "simple":
                                    self.assertEqual(got, [False, False, True], f"{label}: Simple keeps Library + Devices folded, Assistant open")
                                elif emu != "default":
                                    ws = page.evaluate("(e) => HX.emulator.workspaceFor(e, 'advanced')", emu)
                                    self.assertEqual(got, [ws["browserOpen"], ws["bottomOpen"], ws["dockOpen"]], f"{label}: Advanced opens the layout's own panels")
                                self.assertEqual(page.evaluate("() => [document.documentElement.dataset.emulator, document.documentElement.dataset.layoutMode]"), [emu, mode], label)
                            btn = "#btnTheme" if emu == "default" else "#emuBtnTheme"
                            page.evaluate("() => document.querySelectorAll('.toast').forEach(x => x.remove())")
                            page.click(btn, timeout=CLICK_MS)
                            self.assertIsNotNone(self._open_zoom(page, emu), f"{engine}|{emu}: no Zoom button")
                            page.keyboard.press("Escape")
                        page.wait_for_timeout(250)
                        snaps.append(page.evaluate(snap_js))
                    first = snaps[0]
                    self.assertEqual((first["toolbars"], first["pops"], first["notes"], first["dupIds"]), (1, 2, 1, []), f"{engine}: {first}")
                    self.assertTrue(all(x["tooltips"] <= 1 for x in snaps), f"{engine}: hover tooltips piled up: {snaps}")
                    for later in snaps[1:]:
                        for key in ("nodes", "doc", "win", "ro", "mo", "io"):
                            self.assertEqual(later[key], first[key], f"{engine}: {key} grew while switching layouts: {snaps}")
                    self.assertEqual(errors, [], f"{engine}: page errors {errors[:3]}")
                    ctx.close()
                finally:
                    browser.close()
        self.assertIn("chromium", ran)

    def test_ableton_appbar_is_deduplicated_on_first_load_and_after_reload(self) -> None:
        from playwright.sync_api import sync_playwright

        bar_js = r"""() => {
            const vis = (el) => { for (let n = el; n && n !== document.body; n = n.parentElement) { const cs = getComputedStyle(n); if (cs.display === 'none' || cs.visibility === 'hidden' || n.hidden) return false; }
                const r = el.getBoundingClientRect(); return r.width > 1 && r.height > 1 && r.left >= 0 && r.right <= innerWidth + 1; };
            const nav = document.getElementById('appNav');
            return Array.from(nav.querySelectorAll('button')).filter(b => !b.closest('.top-pop, .hx-more-pop') && vis(b))
                .map(b => (b.id === 'emuBtnTheme' ? 'Theme' : b.id === 'emuBtnZoom' ? 'Zoom' : (b.textContent || '').replace(/\s+/g, ' ').trim()));
        }"""
        expected_tail = ["Mixer", "Review", "DJ", "Looper", "Remix", "✦ Scan", "Theme", "Zoom", "Assistant ▾", "More ▾"]
        ran = []
        with sync_playwright() as p:
            for engine in _ui_engines():
                browser = self._launch(p, engine)
                if browser is None:
                    continue
                ran.append(engine)
                try:
                    for vw, vh in ((1280, 800), (1920, 1080)):
                        label = f"{engine}|{vw}x{vh}"
                        ctx, page, errors = self._new_page(browser, vw, vh, "localStorage.setItem('hx_emulator', 'ableton'); localStorage.setItem('hx_layout_mode', 'advanced');")
                        first = page.evaluate(bar_js)
                        self._boot(page, self.port)
                        reloaded = page.evaluate(bar_js)
                        self.assertEqual(first, reloaded, f"{label}: app bar differs after reload")
                        self.assertEqual(first[-len(expected_tail):], expected_tail, f"{label}: Ableton app bar {first}")
                        for dup in ("Arrange", "Arrangement", "Session"):
                            self.assertNotIn(dup, first, f"{label}: {dup} repeats Ableton's own control bar")
                        for one in expected_tail:
                            self.assertEqual(first.count(one), 1, f"{label}: {one} shown {first.count(one)}x")
                        for sel in ("#btnAblArrange", "#btnAblSession"):
                            self.assertTrue(page.evaluate("(s) => { const b = document.querySelector(s); return !!b && b.getClientRects().length > 0; }", sel), f"{label}: {sel} must be on Ableton's own bar")
                        # every app bar control works after the reload
                        for view in ("mixer", "review", "dj", "looper", "remix"):
                            page.evaluate("(v) => HX.setView(v === 'review' ? 'arrange' : 'review')", view)
                            page.click(f'#emuViewTabs button[data-view="{view}"]', timeout=CLICK_MS)
                            page.wait_for_timeout(60)
                            self.assertEqual(page.evaluate("() => HX.S.ui.view"), view, f"{label}: {view} tab after reload")
                        page.evaluate("() => HX.setView('arrange')")
                        page.click("#emuBtnTheme", timeout=CLICK_MS)
                        page.wait_for_timeout(60)
                        self.assertFalse(page.evaluate("() => document.getElementById('themePopover').hidden"), f"{label}: Theme after reload")
                        page.keyboard.press("Escape")
                        page.click("#emuBtnZoom", timeout=CLICK_MS)
                        page.wait_for_timeout(60)
                        self.assertFalse(page.evaluate("() => document.getElementById('zoomPopover').hidden"), f"{label}: Zoom after reload")
                        page.keyboard.press("Escape")
                        self.assertEqual(errors, [], f"{label}: page errors {errors[:3]}")
                        ctx.close()
                finally:
                    browser.close()
        self.assertIn("chromium", ran)

    def test_theme_layout_note_copy_is_plain_and_names_native(self) -> None:
        src = (DAW_DIR / "js" / "themes.js").read_text(encoding="utf-8")
        self.assertIn("layout colors. Theme and Accent picks are saved and show when Layout is HypnoDAW Native; UI Density still applies here.", src)
        self.assertIn("Switch Layout to HypnoDAW Native", src)
        emu_src = (DAW_DIR / "js" / "emulator.js").read_text(encoding="utf-8")
        self.assertIn("rememberThemeChoice", emu_src)


if __name__ == "__main__":
    unittest.main()
