"""Heavy-session (80-track / 400-clip) real-browser stress, perf budget & regression gate for HypnoDAW.

Prevents regressions like:
  - Uncached per-frame ctx.measureText() loops saturating WKWebView CPU on large sessions
  - Per-clip getComputedStyle() calls inside arrange.js drawClip()
  - Duplicate poll/refresh/device loops in live.js
  - Short 4s plugin_editor_open timeouts in mcp.js
  - Unbatched ResizeObserver reflows in mixer.js
  - Main-window double-free on close in macapp/Hypnomix.swift

Static invariants always run. Real-browser 80-track stress & exhaustive view/settings audit runs
whenever Playwright is installed (and is mandatory when HX_BROWSER_JOB=1), in every engine asked for
with HX_UI_ENGINES (by default Chromium, plus WebKit on a Mac: the desktop app's window is WebKit).

The browser part opens the demo song first (a person's way past the no-engine screen), swaps in the
80-track session, and checks: the 20 forced redraws really draw (canvas calls counted) with almost no
measureText calls and a frame time under FRAME_MEDIAN_LIMIT_MS; all seven views open three laps in a
row, each landing on the view asked for, none slower than VIEW_SWITCH_LIMIT_MS, with no page elements
piling up from lap to lap; the theme and Simple/Advanced each change and change back; no page error,
console error or HTTP 5xx. Measured 2026-12-16 on a busy computer: Chromium redraw 17 ms, Mixer switch
about 320 ms; WebKit redraw 26 ms, Mixer switch about 1,000 ms; +0 to +6 page elements per lap.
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


VIEWS = ("arrange", "session", "mixer", "review", "remix", "dj", "looper")
MEASURE_TEXT_LIMIT = 200      # measureText calls in 20 redraws; measured 0 (thousands before the label cache)
FRAME_MEDIAN_LIMIT_MS = 500   # one forced Arrange redraw; measured 17 ms in Chromium on a busy computer
VIEW_SWITCH_LIMIT_MS = 5000   # one view switch with 80 tracks; measured 30 to 270 ms (Mixer is the slowest)
LAP_NODE_GROWTH_LIMIT = 400   # page elements a second lap of every view may add over the first lap


def _requested_engines() -> list[str]:
    """The engines to run: HX_UI_ENGINES, else Chromium, plus WebKit on a Mac (as tests/test_ui_matrix_all_devices_browser.py)."""
    env = os.environ.get("HX_UI_ENGINES", "").strip()
    if env:
        return [e.strip().lower() for e in env.split(",") if e.strip()]
    return ["chromium", "webkit"] if sys.platform == "darwin" else ["chromium"]


# An 80-track / 400-clip session (audio + MIDI + frozen + reversed + FX badges + long labels), put in place of the demo song.
INJECT_JS = """() => {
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

# Warm up 5 frames, then count canvas calls over 20 forced redraws. drawCalls proves the redraws really happen: with
# none, a measureText count of zero would mean nothing.
REDRAW_JS = """async () => {
  const waitFrame = () => new Promise((r) => requestAnimationFrame(r));
  for (let i = 0; i < 5; i++) {
    if (window.HX.arrange) window.HX.arrange.dirty = true;
    await waitFrame();
  }
  const P = CanvasRenderingContext2D.prototype;
  const counts = { measureText: 0, fillText: 0, fillRect: 0 };
  const orig = {};
  Object.keys(counts).forEach((k) => {
    orig[k] = P[k];
    P[k] = function (...a) { counts[k]++; return orig[k].apply(this, a); };
  });
  const times = [];
  try {
    for (let i = 0; i < 20; i++) {
      const t0 = performance.now();
      if (window.HX.arrange) window.HX.arrange.dirty = true;
      await waitFrame();
      times.push(performance.now() - t0);
    }
  } finally {
    Object.keys(counts).forEach((k) => { P[k] = orig[k]; });
  }
  times.sort((a, b) => a - b);
  return {
    mtCalls: counts.measureText,
    drawCalls: counts.fillText + counts.fillRect,
    textCalls: counts.fillText,
    medianMs: times[Math.floor(times.length / 2)],
    p95Ms: times[Math.floor(times.length * 0.95)],
    tracks: window.HX.S.session.tracks.length,
    mode: document.getElementById('app').dataset.mode,
  };
}"""

# Open every view `laps` times (HX.setView, then two painted frames). Returns the time of each switch, any switch that
# landed on the wrong view, and the page-element count after each lap.
LAPS_JS = """async ([views, laps]) => {
  const app = document.getElementById('app');
  const frames = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const out = { times: {}, wrong: [], nodes: [] };
  for (let lap = 0; lap < laps; lap++) {
    for (const v of views) {
      const t0 = performance.now();
      window.HX.setView(v);
      await frames();
      (out.times[v] = out.times[v] || []).push(Math.round(performance.now() - t0));
      if (app.dataset.view !== v) out.wrong.push('lap ' + (lap + 1) + ': asked for ' + v + ', got ' + app.dataset.view);
    }
    out.nodes.push(document.getElementsByTagName('*').length);
  }
  return out;
}"""


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright not installed")
class HeavyLoadBrowserStress(unittest.TestCase):
    """80-track / 400-clip real-browser stress test measuring measureText calls, frame budget, and view/settings stability."""

    def test_80_track_400_clip_render_budget_and_exhaustive_views(self) -> None:
        self.assertTrue(HAVE_PW, "HX_BROWSER_JOB=1 requires Playwright")
        from tests.test_api_fuzz_and_auth_v170 import AppServer

        ran: list[str] = []
        srv = AppServer()
        try:
            with sync_playwright() as p:
                for name in _requested_engines():
                    browser = None
                    for how in (({}, {"channel": "chrome"}) if name == "chromium" else ({},)):
                        try:
                            browser = getattr(p, name).launch(headless=True, **how)
                            break
                        except Exception as exc:
                            why = str(exc).splitlines()[0]
                    if browser is None:
                        if REQUIRED or name == "chromium":
                            self.fail(f"Could not launch {name} via Playwright: {why}")
                        print(f"[heavy load] {name} is not installed here, so it is not checked: {why}")
                        continue
                    try:
                        self._stress_one_engine(name, browser, srv)
                    finally:
                        browser.close()
                    ran.append(name)
            self.assertTrue(srv.alive(), "the app server stopped under the 80-track stress:\n" + srv.log_text())
        finally:
            if hasattr(srv, "close"):
                srv.close()
            elif hasattr(srv, "stop"):
                srv.stop()
        self.assertIn("chromium", ran)

    def _stress_one_engine(self, name: str, browser, srv) -> None:
        errors: list[str] = []
        http500: list[str] = []
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.add_init_script(
            "try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'})); } catch (e) {}"
        )
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console.error: {m.text}") if m.type == "error" else None)
        page.on("response", lambda r: http500.append(f"{r.status} {r.url}") if r.status >= 500 else None)

        page.goto(f"{srv.base}/daw/", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function("() => window.HX && window.HX.S && window.HX.setView", timeout=20000)

        # No engine runs here, so the page shows its no-engine screen with everything behind it inert. Go in the way a
        # person would, by the demo song, and prove it: before this the test stayed behind that screen (its button
        # search found a hidden button first), so the views and buttons below were never really used.
        demo_btn = page.locator("#noEngine button", has_text="demo song").first
        demo_btn.wait_for(state="visible", timeout=20000)
        demo_btn.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=20000)
        page.wait_for_function("() => window.HX.S.session && window.HX.S.session.tracks", timeout=20000)
        page.wait_for_timeout(500)
        self.assertFalse(page.evaluate("document.getElementById('viewTabs').inert"),
                         f"{name}: the view tabs are still inert after opening the demo song")
        page.evaluate("() => window.HX.setView('arrange')")
        nodes_demo = page.evaluate("document.getElementsByTagName('*').length")

        stats = page.evaluate(INJECT_JS)
        self.assertEqual(stats["tracks"], 80)
        self.assertEqual(stats["clips"], 400)

        perf = page.evaluate(REDRAW_JS)
        nodes_heavy = page.evaluate("document.getElementsByTagName('*').length")
        print(
            f"\n{name} 80-track/400-clip stress: measureText={perf['mtCalls']} over 20 redraws, "
            f"median={perf['medianMs']:.1f}ms, p95={perf['p95Ms']:.1f}ms, "
            f"canvas draw calls={perf['drawCalls']} ({perf['textCalls']} text), "
            f"page elements {nodes_demo} -> {nodes_heavy}"
        )
        self.assertEqual(perf["mode"], "demo", f"{name}: the page left the demo song during the stress")
        self.assertEqual(perf["tracks"], 80, f"{name}: the 80-track session was replaced while it was being drawn")
        self.assertGreater(nodes_heavy, nodes_demo + 80,
                           f"{name}: the 80 tracks were not built on the page ({nodes_demo} -> {nodes_heavy} elements)")
        self.assertGreater(perf["drawCalls"], 20,
                           f"{name}: the 20 forced redraws drew nothing, so the measureText count proves nothing")
        # With caching, steady-state redraws should make near-zero measureText calls (not thousands!)
        self.assertLess(
            perf["mtCalls"],
            MEASURE_TEXT_LIMIT,
            f"{name}: measureText thrashing under 80-track load: {perf['mtCalls']} calls in 20 frames",
        )
        self.assertLess(perf["medianMs"], FRAME_MEDIAN_LIMIT_MS,
                        f"{name}: one Arrange redraw of 80 tracks takes {perf['medianMs']:.0f} ms (median of 20)")

        # Every view, three laps, under the 80-track load: each switch lands, none is very slow, and the laps after the
        # first (which builds each view) add no pile of page elements.
        laps = page.evaluate(LAPS_JS, [list(VIEWS), 3])
        slowest = {v: max(ts) for v, ts in laps["times"].items()}
        print(f"{name} 80-track view switches (ms, 3 laps): {laps['times']}; page elements after each lap {laps['nodes']}")
        self.assertEqual(laps["wrong"], [], f"{name}: a view switch under 80-track load landed on the wrong view")
        self.assertLess(max(slowest.values()), VIEW_SWITCH_LIMIT_MS,
                        f"{name}: a view switch with 80 tracks is very slow: {slowest}")
        self.assertLessEqual(laps["nodes"][2] - laps["nodes"][1], LAP_NODE_GROWTH_LIMIT,
                             f"{name}: page elements keep growing lap after lap with 80 tracks: {laps['nodes']}")
        self.assertEqual(page.evaluate("window.HX.S.session.tracks.length"), 80,
                         f"{name}: the 80-track session did not survive the view switches")

        # Theme and Simple/Advanced under load: each change takes effect and changing back restores it.
        theme0 = page.evaluate("document.documentElement.dataset.theme || 'dark'")
        page.evaluate("() => window.HX.toggleTheme()")
        page.wait_for_timeout(120)
        theme1 = page.evaluate("document.documentElement.dataset.theme || 'dark'")
        self.assertNotEqual(theme1, theme0, f"{name}: the theme did not change under 80-track load")
        page.evaluate("() => window.HX.toggleTheme()")
        page.wait_for_timeout(120)
        self.assertEqual(page.evaluate("document.documentElement.dataset.theme || 'dark'"), theme0,
                         f"{name}: changing the theme twice did not come back to {theme0}")
        simple = page.locator("#btnSimpleMode").first
        self.assertTrue(simple.is_visible(), f"{name}: the Simple/Advanced button is not shown")
        mode0 = page.evaluate("document.documentElement.dataset.layoutMode")
        simple.click()
        page.wait_for_timeout(200)
        mode1 = page.evaluate("document.documentElement.dataset.layoutMode")
        self.assertNotEqual(mode1, mode0, f"{name}: the Simple/Advanced button did nothing under 80-track load")
        simple.click()
        page.wait_for_timeout(200)
        self.assertEqual(page.evaluate("document.documentElement.dataset.layoutMode"), mode0,
                         f"{name}: pressing Simple/Advanced twice did not come back to {mode0}")
        theme_btn = page.locator("#btnTheme").first
        self.assertTrue(theme_btn.is_visible(), f"{name}: the Themes button is not shown")
        theme_btn.click()
        page.wait_for_timeout(150)
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)

        ctx.close()
        self.assertEqual(http500, [], f"{name}: HTTP 5xx under 80-track stress: {http500}")
        self.assertEqual(errors, [], f"{name}: browser errors under 80-track stress: {errors}")


if __name__ == "__main__":
    unittest.main()
