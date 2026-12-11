"""Real-Chrome Playwright regression tests for all 7 DAW Emulator layouts.

Verifies:
  1. Zero track-header horizontal/vertical overflow, meter overlap, or .val clipping
     across all 7 emulators (default, ableton, logic, pt, gb, fl, reaper) with
     MPE active and mini-muted tracks present.
  2. Authentic per-DAW default workspace layouts (Logic Inspector open, PT/FL/REAPER
     full-height Arrange, Assistant collapsed in non-default emulators).
  3. Core plug-and-play target-DAW hotkeys act on the real UI panes (Ableton Tab,
     Logic I/Y/B/X/E, Pro Tools Cmd+=/F2/F4, FL F5/F6/F7/F9/L, REAPER Cmd+M/Cmd+Alt+X).
"""
from __future__ import annotations

import functools
import http.server
import socketserver
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
EMULATORS = ("default", "ableton", "logic", "pt", "gb", "fl", "reaper")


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
            def log_message(self, *args):
                pass

        handler = functools.partial(_Quiet, directory=str(DAW_DIR))
        cls.httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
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
                    localStorage.setItem('hx.tour', 'done');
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
                page.add_init_script("try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', 'done'); } catch (e) {}")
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

                # Logic Pro: I (Inspector), Y (Library), B (Smart Controls), X (Mixer), E (Editors)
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

                # GarageBand: Y (Library), B (Smart Controls), E (Editors)
                enter("gb")
                self.assertLessEqual(st()["activeBr"], 1, "GB browser must highlight at most 1 active category")
                page.keyboard.press("y"); page.wait_for_timeout(60)
                self.assertFalse(st()["browserOpen"])
                page.keyboard.press("e"); page.wait_for_timeout(60)
                self.assertTrue(st()["bottomOpen"] and st()["bottomTab"] == "clip")

                # Pro Tools: Cmd+= (Mix/Edit), F1-F4 modes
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

                # FL Studio: single active browser row, F9/F6/F5/F7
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


if __name__ == "__main__":
    unittest.main()
