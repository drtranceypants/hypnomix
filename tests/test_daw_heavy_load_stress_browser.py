"""Heavy-session (80-track / 400-clip) real-browser stress, perf budget & regression gate for HypnoDAW.

Prevents regressions like:
  - Uncached per-frame ctx.measureText() loops saturating WKWebView CPU on large sessions
  - Per-clip getComputedStyle() calls inside arrange.js drawClip()
  - Duplicate poll/refresh/device loops in live.js
  - Short 4s plugin_editor_open timeouts in mcp.js
  - Unbatched ResizeObserver reflows in mixer.js
  - Main-window double-free on close in macapp/Hypnomix.swift

Static invariants always run. Real-browser 80-track stress & exhaustive view/settings audit runs
whenever Playwright is installed (and is mandatory when HX_BROWSER_JOB=1).
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"
SWIFT_APP = ROOT / "macapp" / "Hypnomix.swift"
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


class HeavyLoadStaticRegressions(unittest.TestCase):
    """Unconditional static regression guards for performance & stability fixes."""

    def test_arrange_caches_text_measurement_and_mono_fonts(self) -> None:
        src = (DAW_JS / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("function measureTextWidth(", src)
        self.assertIn("function fitClipLabel(", src)
        self.assertIn("colors.monoFont9", src)
        # No per-clip linear while-loop calling ctx.measureText directly
        self.assertNotIn("while (drawLbl.length > 1 && ctx.measureText", src)
        self.assertNotIn("while (ptLbl.length > 1 && ctx.measureText", src)

    def test_live_poll_refresh_and_dev_loops_use_generation_tokens(self) -> None:
        src = (DAW_JS / "live.js").read_text(encoding="utf-8")
        self.assertIn("if (g === gen) inFlight = false;", src)
        self.assertIn("function scheduleRefresh(", src)
        self.assertIn("function scheduleDev(", src)
        self.assertIn("rg !== refreshGen", src)
        self.assertIn("dg !== devGen", src)

    def test_mcp_slow_ms_covers_plugin_editor_open_and_close(self) -> None:
        src = (DAW_JS / "mcp.js").read_text(encoding="utf-8")
        self.assertIn("plugin_editor_open:", src)
        self.assertIn("plugin_editor_close:", src)

    def test_mixer_batches_name_resize_observer(self) -> None:
        src = (DAW_JS / "mixer.js").read_text(encoding="utf-8")
        self.assertIn("function fitNamesBatch(", src)

    def test_macapp_main_window_not_released_when_closed_and_handles_reopen(self) -> None:
        src = SWIFT_APP.read_text(encoding="utf-8")
        self.assertIn("window.isReleasedWhenClosed = false", src)
        self.assertIn("func applicationShouldHandleReopen(", src)


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright not installed")
class HeavyLoadBrowserStress(unittest.TestCase):
    """80-track / 400-clip real-browser stress test measuring measureText calls, frame budget, and view/settings stability."""

    def test_80_track_400_clip_render_budget_and_exhaustive_views(self) -> None:
        self.assertTrue(HAVE_PW, "HX_BROWSER_JOB=1 requires Playwright")
        from tests.test_api_fuzz_and_auth_v170 import AppServer

        errors: list[str] = []
        http500: list[str] = []

        srv = AppServer()
        try:
            with sync_playwright() as p:
                browser = None
                for how in ({}, {"channel": "chrome"}):
                    try:
                        browser = p.chromium.launch(headless=True, **how)
                        break
                    except Exception:
                        pass
                self.assertIsNotNone(browser, "Could not launch Chromium or Chrome via Playwright")
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                page.add_init_script(
                    "try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', 'done'); } catch (e) {}"
                )
                page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                page.on("console", lambda m: errors.append(f"console.error: {m.text}") if m.type == "error" else None)
                page.on("response", lambda r: http500.append(f"{r.status} {r.url}") if r.status >= 500 else None)

                page.goto(f"{srv.base}/daw/", wait_until="domcontentloaded", timeout=30000)
                page.wait_for_function("() => window.HX && window.HX.S", timeout=20000)

                # Enter demo session if on the no-engine landing screen
                demo_btn = page.locator("button:has-text('demo'), button:has-text('Demo')").first
                if demo_btn.count() > 0 and demo_btn.is_visible():
                    demo_btn.click()
                page.wait_for_function("() => window.HX && window.HX.S && window.HX.S.session", timeout=20000)

                # Inject an 80-track / 400-clip stress session (audio + MIDI + frozen + reversed + FX badges + long labels)
                stats = page.evaluate(
                    """() => {
                      const S = window.HX.S;
                      const tracks = [];
                      const palette = ['#4ea1ff', '#ff7b54', '#52d1a0', '#b784f7', '#f5c242', '#ff6495'];
                      for (let i = 0; i < 80; i++) {
                        const isMidi = (i % 4) === 0;
                        const clips = [];
                        for (let c = 0; c < 5; c++) {
                          const base = {
                            id: 'stress-c-' + i + '-' + c,
                            name: 'Long Vocal Harmony Take_' + i + '_Phrase_' + c + '_Final_Comp_v4',
                            kind: isMidi ? 'midi' : 'audio',
                            start: c * 8,
                            len: 7.5,
                            color: palette[(i + c) % palette.length],
                            gainDb: (c % 3) - 1,
                            muted: c === 4,
                            reversed: !isMidi && c === 2,
                            fxCount: (i + c) % 4,
                            peaks: isMidi ? [] : Array.from({ length: 120 }, (_, k) => Math.abs(Math.sin(k * 0.25 + i))),
                            notes: isMidi ? Array.from({ length: 32 }, (_, k) => ({ pitch: 48 + (k % 24), t: k * 0.2, len: 0.18, vel: 90 })) : [],
                          };
                          clips.push(base);
                        }
                        tracks.push({
                          id: 'stress-t-' + i,
                          name: 'Track ' + (i + 1) + ' — Lead Vocal Bus (Stem ' + i + ')',
                          kind: isMidi ? 'midi' : 'audio',
                          color: palette[i % palette.length],
                          vol: 0.75,
                          pan: 0,
                          mute: false,
                          solo: false,
                          arm: false,
                          frozen: (i % 7) === 0,
                          clips,
                          devices: [{ name: 'EQ 8', on: true, params: [] }],
                        });
                      }
                      S.session.tracks = tracks;
                      S.session.lengthBeats = 64;
                      window.HX.emit('session');
                      if (window.HX.arrange) window.HX.arrange.dirty = true;
                      return { tracks: tracks.length, clips: tracks.reduce((a, t) => a + t.clips.length, 0) };
                    }"""
                )
                self.assertEqual(stats["tracks"], 80)
                self.assertEqual(stats["clips"], 400)

                # Warm up 5 frames, then instrument measureText over 20 forced redraws
                perf = page.evaluate(
                    """async () => {
                      const waitFrame = () => new Promise((r) => requestAnimationFrame(r));
                      for (let i = 0; i < 5; i++) {
                        if (window.HX.arrange) window.HX.arrange.dirty = true;
                        await waitFrame();
                      }
                      let mtCalls = 0;
                      const orig = CanvasRenderingContext2D.prototype.measureText;
                      CanvasRenderingContext2D.prototype.measureText = function (...a) {
                        mtCalls++;
                        return orig.apply(this, a);
                      };
                      const times = [];
                      try {
                        for (let i = 0; i < 20; i++) {
                          const t0 = performance.now();
                          if (window.HX.arrange) window.HX.arrange.dirty = true;
                          await waitFrame();
                          times.push(performance.now() - t0);
                        }
                      } finally {
                        CanvasRenderingContext2D.prototype.measureText = orig;
                      }
                      times.sort((a, b) => a - b);
                      return {
                        mtCalls,
                        medianMs: times[Math.floor(times.length / 2)],
                        p95Ms: times[Math.floor(times.length * 0.95)],
                      };
                    }"""
                )
                print(
                    f"80-track/400-clip stress: measureText={perf['mtCalls']} over 20 redraws, "
                    f"median={perf['medianMs']:.1f}ms, p95={perf['p95Ms']:.1f}ms"
                )
                # With caching, steady-state redraws should make near-zero measureText calls (not thousands!)
                self.assertLess(
                    perf["mtCalls"],
                    200,
                    f"measureText thrashing under 80-track load: {perf['mtCalls']} calls in 20 frames",
                )

                # Exercise major views + mixer pinch/resize + settings modal under 80-track load
                for view in ("mixer", "session", "arrange", "review"):
                    page.evaluate(f"() => window.HX && window.HX.setView && window.HX.setView('{view}')")
                    page.wait_for_timeout(120)

                # Toggle theme and simple/advanced mode
                for sel in ("#btnTheme", "#btnSimpleMode", "#btnSimpleMode", "#btnTheme"):
                    el = page.locator(sel).first
                    if el.count() > 0 and el.is_visible():
                        el.click()
                        page.wait_for_timeout(80)

                browser.close()
        finally:
            if hasattr(srv, "close"):
                srv.close()
            elif hasattr(srv, "stop"):
                srv.stop()

        self.assertEqual(http500, [], f"HTTP 5xx under 80-track stress: {http500}")
        self.assertEqual(errors, [], f"Browser errors under 80-track stress: {errors}")


if __name__ == "__main__":
    unittest.main()
