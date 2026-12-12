"""HypnoMix Studio in a real browser: every main view, both themes, two laptop screen sizes, plus a speed check.

Runs the real app server (tests.test_api_fuzz_and_auth_v170.AppServer: a child process in its own temporary home, no
engine) and drives /daw/ in headless Chromium with Playwright, on the demo song (chosen from the no-engine screen). For each theme (Dark, Light) and window size (1024x700, 1440x900,
1280x800) it opens every view (Arrange, Session, Mixer, Review, Modular, DJ, Looper) by clicking its tab, after first
checking with document.elementFromPoint that nothing covers the tab, and fails on:

  * any uncaught page error, any console.error, any HTTP 5xx answer;
  * a tab hidden under something else, or a click that does not change the view;
  * the View menu not closing on Escape.

The speed check clicks through the views 20 times in a row and reports the 95th-percentile switch time (click to the
next painted frame), the long tasks (over 50 ms) the browser saw, and how many page elements were added. It fails only
on clear regressions (limits below), so a slow CI computer does not make it flaky; the numbers are printed every run.

Playwright missing: skipped, except in the CI browser job (HX_BROWSER_JOB=1), where that is a failure.
Run it with:  python -m pytest -v tests/test_browser_chaos_and_perf_v170.py
"""
from __future__ import annotations

import os
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VIEWS = ("arrange", "session", "mixer", "review", "modular", "dj", "looper")
THEMES = ("dark", "light")
SIZES = ((1440, 900), (1280, 800), (1024, 700))   # 1024x700: a small laptop window (found the Chain Library confirm bug)
SWITCHES = 20
P95_LIMIT_MS = 2500          # a view switch slower than this at the 95th percentile is a regression, not noise
NODE_GROWTH_LIMIT = 0.25     # after 20 switches back to Arrange, at most 25% more page elements than before
REQUIRED = os.environ.get("HX_BROWSER_JOB") == "1"


def _real_home() -> Path:
    """tests/_isolate moves HOME; the browsers Playwright downloaded live under the person's real home."""
    real = os.environ.get("HX_TESTS_REAL_HOME")
    return Path(real) if real else Path.home()


def _point_playwright_at_real_cache() -> None:
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return
    home = _real_home()
    for c in (home / "Library" / "Caches" / "ms-playwright", home / ".cache" / "ms-playwright",
              Path(os.environ.get("LOCALAPPDATA", str(home))) / "ms-playwright"):
        if c.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(c)
            return


try:
    _point_playwright_at_real_cache()
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except Exception:  # pragma: no cover - depends on the machine
    HAVE_PW = False
    sync_playwright = None

INIT = """
try { localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', 'done'); } catch (e) {}
window.__hxLong = [];
try {
  new PerformanceObserver(function (l) { l.getEntries().forEach(function (e) { window.__hxLong.push(e.duration); }); })
    .observe({ type: 'longtask', buffered: true });
} catch (e) {}
"""

# Click a view's tab and resolve when the view has changed and the browser has painted the next frame.
SWITCH_JS = """
async (v) => {
  const b = document.querySelector('#viewTabs button[data-view="' + v + '"]');
  const t0 = performance.now();
  b.click();
  const app = document.getElementById('app');
  for (let i = 0; i < 200 && app.dataset.view !== v; i++) await new Promise(r => setTimeout(r, 5));
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  return { ms: performance.now() - t0, view: app.dataset.view };
}
"""

# What sits on top of the middle of each view tab (elementFromPoint): the tab itself, or something covering it.
HIT_JS = """
() => Array.from(document.querySelectorAll('#viewTabs button[data-view]')).filter(b => !b.hidden && b.offsetParent)
  .map(b => {
    const r = b.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    const el = document.elementFromPoint(x, y);
    const ok = !!el && (el === b || b.contains(el));
    return { view: b.dataset.view, ok, w: r.width, h: r.height,
             on: el ? (el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
                       (el.className && typeof el.className === 'string' ? '.' + el.className.split(' ').join('.') : ''))
                    : 'nothing (off screen)' };
  })
"""

SET_THEME_JS = """
(t) => {
  if (t === 'light') document.documentElement.dataset.theme = 'light';
  else delete document.documentElement.dataset.theme;
  if (window.HX && HX.emit) HX.emit('theme');
  return getComputedStyle(document.body).backgroundColor;
}
"""


NODES = "document.getElementsByTagName('*').length"


def p95(xs):
    s = sorted(xs)
    return s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed (pip install playwright)")
class BrowserChaosAndPerf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not HAVE_PW:
            raise AssertionError("HX_BROWSER_JOB=1 but Playwright cannot be imported")
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.pw = sync_playwright().start()
        cls.browser, errors = None, []
        for how in ({}, {"channel": "chrome"}):
            try:
                cls.browser = cls.pw.chromium.launch(headless=True, **how)
                break
            except Exception as e:
                errors.append(f"{how or 'bundled chromium'}: {str(e).splitlines()[0]}")
        if cls.browser is None:
            cls.pw.stop()
            cls.srv.close()
            msg = "no Chromium could start: " + "; ".join(errors)
            if REQUIRED:
                raise AssertionError(msg)
            raise unittest.SkipTest(msg)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.pw.stop()
        finally:
            cls.srv.close()

    def open_app(self, width, height):
        """A fresh page on /daw/ with every error recorded in self.events."""
        ctx = self.browser.new_context(viewport={"width": width, "height": height})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        events = []
        page.on("pageerror", lambda e: events.append(f"page error: {str(e)[:300]}"))
        page.on("console", lambda m: m.type == "error" and events.append(
            f"console.error: {m.text[:300]} ({(m.location or {}).get('url', '')[-60:]})"))
        page.on("response", lambda r: r.status >= 500 and events.append(f"HTTP {r.status}: {r.url[-100:]}"))
        page.add_init_script(INIT)
        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.setView && document.getElementById('app')", timeout=30000)
        page.wait_for_timeout(1500)        # let the first-load work (catalogues, meters) settle
        # No engine runs here, so the app shows its "Looking for the engine" screen and makes the view tabs inert (on
        # purpose: app.js setMode). Take the way a person would: the demo song.
        self.assertTrue(page.evaluate("document.getElementById('viewTabs').inert"),
                        "with no engine the view tabs should be inert behind the no-engine screen")
        page.locator("#noEngine button", has_text="demo song").first.click()
        page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.wait_for_timeout(1000)
        return page, events

    def test_every_view_in_both_themes_and_both_sizes(self):
        problems = []
        for width, height in SIZES:
            for theme in THEMES:
                where = f"{theme} {width}x{height}"
                page, events = self.open_app(width, height)
                bg = page.evaluate(SET_THEME_JS, theme)
                page.wait_for_timeout(200)
                for v in VIEWS:
                    for hit in page.evaluate(HIT_JS):
                        if not hit["ok"] and hit["w"] > 0:
                            problems.append(f"{where}: the {hit['view']} tab is covered by {hit['on']}")
                    box = page.locator(f'#viewTabs button[data-view="{v}"]').bounding_box()
                    if not box:
                        problems.append(f"{where}: no visible {v} tab")
                        continue
                    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)   # a real click
                    try:
                        page.wait_for_function("(v) => document.getElementById('app').dataset.view === v", arg=v,
                                               timeout=5000)
                    except Exception:
                        now = page.evaluate("document.getElementById('app').dataset.view")
                        problems.append(f"{where}: clicking the {v} tab left the view on {now}")
                    page.wait_for_timeout(250)
                    problems += [f"{where} {v}: {e}" for e in events]
                    events.clear()
                print(f"\n{where}: body background {bg}, {page.evaluate(NODES)}"
                      " page elements")
        self.assertTrue(self.srv.alive(), "the app server stopped:\n" + self.srv.log_text())
        self.assertEqual(problems, [], "\n".join(problems[:60]))

    def test_escape_closes_the_view_menu(self):
        page, events = self.open_app(1440, 900)
        btn = page.locator("#btnViewMenu")
        if not btn.is_visible():
            self.skipTest("the View menu button is not shown at this size")
        btn.click()
        page.wait_for_function("() => !document.getElementById('viewPop').hidden", timeout=3000)
        box = page.locator("#viewPop").bounding_box()
        top = page.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y);"
                            " return !!e && !!e.closest('#viewPop'); }",
                            [box["x"] + box["width"] / 2, box["y"] + min(20, box["height"] / 2)])
        self.assertTrue(top, "the open View menu is covered by another element")
        page.keyboard.press("Escape")
        try:
            page.wait_for_function("() => document.getElementById('viewPop').hidden", timeout=2000)
        except Exception:
            self.fail("Escape did not close the View menu")
        self.assertEqual(page.get_attribute("#btnViewMenu", "aria-expanded"), "false",
                         "the View menu closed but its button still says it is open")
        self.assertEqual(events, [])

    def test_rapid_view_switching_speed_and_memory(self):
        page, events = self.open_app(1440, 900)
        page.evaluate("HX.setView('arrange')")
        page.wait_for_timeout(500)
        # one warm-up lap, so first-open work (lazy modules, the Modular rack's build) is not counted as switching
        for v in VIEWS:
            page.evaluate(SWITCH_JS, v)
        page.evaluate(SWITCH_JS, "arrange")
        page.wait_for_timeout(500)
        nodes0 = page.evaluate("document.getElementsByTagName('*').length")
        page.evaluate("window.__hxLong = []")
        order = [v for v in VIEWS[1:]] + ["arrange"]
        times, wrong = [], []
        for i in range(SWITCHES):
            v = order[i % len(order)]
            r = page.evaluate(SWITCH_JS, v)
            times.append(r["ms"])
            if r["view"] != v:
                wrong.append(f"switch {i + 1}: asked for {v}, got {r['view']}")
        page.evaluate(SWITCH_JS, "arrange")
        page.wait_for_timeout(800)
        nodes1 = page.evaluate("document.getElementsByTagName('*').length")
        longs = page.evaluate("window.__hxLong")
        heap = page.evaluate("performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1048576) : -1")
        print(f"\nview switches: {SWITCHES}, p95 {p95(times):.0f} ms, median {sorted(times)[len(times) // 2]:.0f} ms, "
              f"max {max(times):.0f} ms; long tasks {len(longs)} (longest {max(longs or [0]):.0f} ms); "
              f"page elements {nodes0} -> {nodes1} ({nodes1 - nodes0:+d}); JS heap {heap} MB")
        self.assertEqual(wrong, [])
        self.assertEqual(events, [], "\n".join(events[:40]))
        self.assertLess(p95(times), P95_LIMIT_MS, f"view switching is slow: {[round(t) for t in times]}")
        self.assertLessEqual(nodes1 - nodes0, max(200, int(nodes0 * NODE_GROWTH_LIMIT)),
                             f"page elements grew from {nodes0} to {nodes1} over {SWITCHES} view switches (a leak?)")


if __name__ == "__main__":
    unittest.main()
