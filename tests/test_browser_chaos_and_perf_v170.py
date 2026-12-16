"""HypnoDAW in real browsers: every main view, both themes, Simple and Advanced, three zoom levels, plus speed checks.

Runs the real app server (tests.test_api_fuzz_and_auth_v170.AppServer: a child process in its own temporary home, no
engine) and drives /daw/ with Playwright on the demo song (chosen from the no-engine screen).

Chromium, three window sizes (1024x700, 1440x900, 1280x800), Dark and Light: opens every view (Arrange, Session, Mixer,
Review, Remix, DJ, Looper) by clicking its tab, after first checking with document.elementFromPoint that nothing covers
the tab, and fails on:

  * any uncaught page error, any console.error, any HTTP 5xx answer;
  * a tab hidden under something else, or a click that does not change the view;
  * the View menu not closing on Escape.

Every engine asked for (HX_UI_ENGINES, e.g. "chromium,webkit"; by default Chromium, plus WebKit on a Mac, which is
what the desktop app's window uses):

  * the layout mode (Simple, Advanced), theme (Dark, Light) and zoom (70, 100, 130 %) saved in the browser are the
    ones the page starts with, in a set of six starts that pairs every value of one with every value of the others;
  * 14 timed view switches in each of those starts add no page elements, no window/document event listeners and no
    repeating timers, and leave the app's panel state as it was (measured 2026-12-16: +0 of each in all 38 starts
    tried, in both engines);
  * every top-bar menu opens with all its commands on screen and closes on Escape, at zoom 100 and 130 (the
    Assistant menu, whose list of AI programs arrives after it opens, is measured again once the list is in).

StartScreenAssistantLiveHelpAndImport (same server, same engines) covers what a person meets around a session:

  * the start screen's three large buttons are real buttons ("Import Project" was an unstyled <div>), and a pop-up
    Assistant window left open last time does not sit on top of them;
  * the Assistant's minimize button hides it docked, floating and with the small pop-up placement on at load;
  * Live Help: one dialog however often it is asked for, a half-typed bug note and the cursor survive the 4-second
    check, Enter sends the note, page shortcuts do nothing behind the dialog, and a "Live Help" pill stays on
    screen after the dialog is closed and opens it again (in the status bar, and on the start screen);
  * the import progress card is a progress bar to a screen reader, stays up through failed progress checks (HTTP
    502), gives up only after six in a row, and never covers the setup card in the same corner.

The speed check clicks through the views 20 times in a row and reports the 95th-percentile and median switch time
(click to the next painted frame), the long tasks (over 50 ms) the browser saw, how many page elements, listeners and
timers were added, and how many animation frames a second the idle page asks for. Time limits are far above the
measured numbers (Chromium median 30 ms, WebKit median 110 to 290 ms on a busy computer), so a slow CI computer does
not make it flaky; the leak limits are tight, because the measured growth is zero. The numbers are printed every run.

Playwright missing: skipped, except in the CI browser job (HX_BROWSER_JOB=1), where that is a failure.
Run it with:  python -m pytest -v -s tests/test_browser_chaos_and_perf_v170.py
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VIEWS = ("arrange", "session", "mixer", "review", "remix", "dj", "looper")
THEMES = ("dark", "light")
SIZES = ((1440, 900), (1280, 800), (1024, 700))   # 1024x700: a small laptop window (found the Chain Library confirm bug)
SWITCHES = 20
P95_LIMIT_MS = 2500          # a view switch slower than this at the 95th percentile is a regression, not noise
MEDIAN_LIMIT_MS = 1000       # measured medians: Chromium 27 to 44 ms, WebKit 112 to 292 ms (load average over 30)
NODE_GROWTH_LIMIT = 150      # page elements added by a run of view switches; measured +0 (about 7,700 elements)
LISTENER_GROWTH_LIMIT = 3    # window/document/body listeners added; measured +0 (243 before and after)
TIMER_GROWTH_LIMIT = 1       # setInterval timers left running; measured +0 (8 before and after)
IDLE_FRAMES_LIMIT = 100      # Chromium asks for 60 frames a second when idle (one loop); 120 would be a second loop
REQUIRED = os.environ.get("HX_BROWSER_JOB") == "1"

# (layout mode, theme, zoom %): six starts in which every mode meets every theme and zoom, and every theme every zoom.
MATRIX = (
    ("simple", "dark", 70), ("advanced", "light", 70),
    ("simple", "light", 100), ("advanced", "dark", 100),
    ("simple", "dark", 130), ("advanced", "light", 130),
)
# The starts the menus are opened in: the page as it first comes up, then both layout modes at the largest zoom.
# (The Assistant menu used to open past the right edge of a 1440-wide window at zoom 100 and 130.)
MENU_STARTS = (None, {"layout": "simple", "theme": "dark", "zoom": 130}, {"layout": "advanced", "theme": "dark", "zoom": 130})


def _requested_engines() -> list[str]:
    """The engines to run: HX_UI_ENGINES, else Chromium, plus WebKit on a Mac (as tests/test_ui_matrix_all_devices_browser.py)."""
    env = os.environ.get("HX_UI_ENGINES", "").strip()
    if env:
        return [e.strip().lower() for e in env.split(",") if e.strip()]
    return ["chromium", "webkit"] if sys.platform == "darwin" else ["chromium"]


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

# Runs before the page's own scripts. __CFG__ is null, or the layout mode, theme and zoom to save before the first
# load (once per tab, so a setting the page changes later is not put back on a reload). It also counts what a leak
# would add: animation-frame requests, listeners on the window/document/body, and repeating timers.
INIT = """
(() => {
  const cfg = null; /*__CFG__*/
  try {
    localStorage.setItem('hx.tourPrompted', '1'); localStorage.setItem('hx.tour', 'done');
    if (cfg && !sessionStorage.getItem('__hxChaosSeeded')) {
      sessionStorage.setItem('__hxChaosSeeded', '1');
      localStorage.setItem('hx_layout_mode', cfg.layout);
      localStorage.setItem('hx_theme', cfg.theme);
      localStorage.setItem('hx.uiZoom', String(cfg.zoom));
    }
  } catch (e) {}
  window.__hxLong = [];
  try {
    new PerformanceObserver(function (l) { l.getEntries().forEach(function (e) { window.__hxLong.push(e.duration); }); })
      .observe({ type: 'longtask', buffered: true });
  } catch (e) {}
  const C = window.__hxCount = { raf: 0, listeners: 0, timers: new Set() };
  const raf = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = function (fn) { C.raf++; return raf(fn); };
  const global = (t) => t === window || t === document || t === document.body || t === document.documentElement;
  const add = EventTarget.prototype.addEventListener, rem = EventTarget.prototype.removeEventListener;
  EventTarget.prototype.addEventListener = function (t, f, o) { if (global(this)) C.listeners++; return add.call(this, t, f, o); };
  EventTarget.prototype.removeEventListener = function (t, f, o) { if (global(this)) C.listeners--; return rem.call(this, t, f, o); };
  const si = window.setInterval.bind(window), ci = window.clearInterval.bind(window);
  window.setInterval = function (...a) { const id = si(...a); C.timers.add(id); return id; };
  window.clearInterval = function (id) { C.timers.delete(id); return ci(id); };
})();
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

# Everything a run of view switches must leave as it found it, plus what the page started with.
STATE_JS = """
() => ({
  nodes: document.getElementsByTagName('*').length,
  listeners: window.__hxCount.listeners,
  timers: window.__hxCount.timers.size,
  heap: performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1048576) : -1,
  view: document.getElementById('app').dataset.view,
  panels: document.getElementById('app').className.trim().split(/\\s+/).sort().join(' '),
  layout: document.documentElement.dataset.layoutMode,
  theme: document.documentElement.dataset.theme || 'dark',
  zoom: document.documentElement.dataset.uiZoom,
  uiScale: parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--ui-scale')),
})
"""

# Animation frames the idle page asks for in a second (60: one loop on a 60 Hz screen).
IDLE_FRAMES_JS = """
async () => {
  const C = window.__hxCount, r0 = C.raf, t0 = performance.now();
  await new Promise((r) => setTimeout(r, 2000));
  return Math.round((C.raf - r0) / ((performance.now() - t0) / 1000));
}
"""

# The top-bar menu buttons a person can see.
MENUS_JS = """
() => Array.from(document.querySelectorAll('.top-menu-btn[aria-controls]')).filter((b) => {
    const r = b.getBoundingClientRect();
    return !b.hidden && r.width > 0 && getComputedStyle(b).visibility !== 'hidden';
  }).map((b) => ({ id: b.id, pop: b.getAttribute('aria-controls') }))
"""

# An open menu: is it shown, how many commands it has, and how many of them are off screen or under something else.
MENU_INFO_JS = """
(popId) => {
  const p = document.getElementById(popId);
  if (!p) return { missing: true };
  const r = p.getBoundingClientRect();
  const items = Array.from(p.querySelectorAll('button, a')).filter((b) => !b.hidden && b.getBoundingClientRect().height > 0);
  const scrollable = p.scrollHeight > p.clientHeight + 1;
  const off = items.filter((b) => { const q = b.getBoundingClientRect();
    return q.right > innerWidth + 1 || q.left < -1 || q.top < -1 || (!scrollable && q.bottom > innerHeight + 1); }).length;
  const covered = items.filter((b) => { const q = b.getBoundingClientRect();
    if (q.bottom > innerHeight || q.top < 0 || q.right > innerWidth || q.left < 0) return false;
    const e = document.elementFromPoint(q.left + q.width / 2, q.top + q.height / 2);
    return !(e && (e === b || b.contains(e) || p.contains(e))); }).length;
  const boxOff = r.right > innerWidth + 1 || r.left < -1 || r.top < -1 || r.bottom > innerHeight + 1;
  return { hidden: p.hidden, items: items.length, off, covered, boxOff, loading: /Loading/.test(p.textContent || ''),
           rect: [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)],
           window: [innerWidth, innerHeight] };
}
"""

NODES = "document.getElementsByTagName('*').length"


def p95(xs):
    s = sorted(xs)
    return s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]


def median(xs):
    return sorted(xs)[len(xs) // 2]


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
        cls.browsers = {"chromium": cls.browser}

    @classmethod
    def tearDownClass(cls):
        try:
            for b in cls.browsers.values():
                if b is not None:
                    b.close()
            cls.pw.stop()
        finally:
            cls.srv.close()

    @classmethod
    def engine(cls, name):
        """The browser for one engine, started once; None when it is not installed here (a failure in the CI job)."""
        if name not in cls.browsers:
            launcher = getattr(cls.pw, name, None)
            if launcher is None:
                raise AssertionError(f"HX_UI_ENGINES names an engine Playwright does not have: {name}")
            try:
                cls.browsers[name] = launcher.launch(headless=True)
            except Exception as e:
                if REQUIRED:
                    raise AssertionError(f"HX_BROWSER_JOB=1 but {name} cannot start: {str(e).splitlines()[0]}")
                print(f"\n[chaos] {name} is not installed here, so it is not checked: {str(e).splitlines()[0]}")
                cls.browsers[name] = None
        return cls.browsers[name]

    def engines(self):
        """(name, browser) for every requested engine that can run here."""
        return [(n, b) for n, b in ((n, self.engine(n)) for n in _requested_engines()) if b is not None]

    def open_app(self, width, height, engine="chromium", cfg=None):
        """A fresh page on /daw/ with every error recorded in self.events. cfg: the layout mode, theme and zoom to start in."""
        # other test files borrow this method without borrowing engine(): fall back to this class's own
        get_engine = getattr(self, "engine", None) or (lambda n: BrowserChaosAndPerf.engine.__func__(type(self), n))
        ctx = get_engine(engine).new_context(viewport={"width": width, "height": height})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        events = []
        page.on("pageerror", lambda e: events.append(f"page error: {str(e)[:300]}"))
        page.on("console", lambda m: m.type == "error" and events.append(
            f"console.error: {m.text[:300]} ({(m.location or {}).get('url', '')[-60:]})"))
        page.on("response", lambda r: r.status >= 500 and events.append(f"HTTP {r.status}: {r.url[-100:]}"))
        page.add_init_script(INIT.replace("null; /*__CFG__*/", json.dumps(cfg) + ";"))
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

    def timed_switches(self, page, count):
        """One warm-up lap, then `count` timed switches ending on Arrange. Returns (times, wrong, before, after)."""
        page.evaluate("HX.setView('arrange')")
        page.wait_for_timeout(300)
        # the warm-up lap keeps first-open work (lazy modules, a view's first build) out of the switching numbers
        for v in VIEWS:
            page.evaluate(SWITCH_JS, v)
        page.evaluate(SWITCH_JS, "arrange")
        page.wait_for_timeout(500)
        before = page.evaluate(STATE_JS)
        page.evaluate("window.__hxLong = []")
        order = [v for v in VIEWS[1:]] + ["arrange"]
        times, wrong = [], []
        for i in range(count):
            v = order[i % len(order)]
            r = page.evaluate(SWITCH_JS, v)
            times.append(r["ms"])
            if r["view"] != v:
                wrong.append(f"switch {i + 1}: asked for {v}, got {r['view']}")
        page.evaluate(SWITCH_JS, "arrange")
        page.wait_for_timeout(800)
        return times, wrong, before, page.evaluate(STATE_JS)

    @staticmethod
    def leaks(before, after):
        """What a run of view switches left behind, as sentences; empty when it left nothing."""
        out = []
        if after["nodes"] - before["nodes"] > NODE_GROWTH_LIMIT:
            out.append(f"page elements grew from {before['nodes']} to {after['nodes']} (a leak?)")
        if after["listeners"] - before["listeners"] > LISTENER_GROWTH_LIMIT:
            out.append(f"window/document event listeners grew from {before['listeners']} to {after['listeners']}"
                       " (a view adds listeners each time it opens and never removes them?)")
        if after["timers"] - before["timers"] > TIMER_GROWTH_LIMIT:
            out.append(f"repeating timers grew from {before['timers']} to {after['timers']}"
                       " (a view starts a timer each time it opens and never stops it?)")
        if after["panels"] != before["panels"]:
            out.append(f"the app's panel state changed from '{before['panels']}' to '{after['panels']}'")
        for key in ("layout", "theme", "zoom"):
            if after[key] != before[key]:
                out.append(f"the {key} changed from {before[key]} to {after[key]}")
        return out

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
        times, wrong, before, after = self.timed_switches(page, SWITCHES)
        longs = page.evaluate("window.__hxLong")
        idle = page.evaluate(IDLE_FRAMES_JS)
        print(f"\nview switches: {SWITCHES}, p95 {p95(times):.0f} ms, median {median(times):.0f} ms, "
              f"max {max(times):.0f} ms; long tasks {len(longs)} (longest {max(longs or [0]):.0f} ms); "
              f"page elements {before['nodes']} -> {after['nodes']} ({after['nodes'] - before['nodes']:+d}); "
              f"listeners {before['listeners']} -> {after['listeners']}; timers {before['timers']} -> {after['timers']}; "
              f"JS heap {after['heap']} MB; idle animation frames asked for {idle}/s")
        self.assertEqual(wrong, [])
        self.assertEqual(events, [], "\n".join(events[:40]))
        self.assertLess(p95(times), P95_LIMIT_MS, f"view switching is slow: {[round(t) for t in times]}")
        self.assertLess(median(times), MEDIAN_LIMIT_MS, f"view switching is slow: {[round(t) for t in times]}")
        self.assertEqual(self.leaks(before, after), [], f"after {SWITCHES} view switches")
        self.assertLessEqual(idle, IDLE_FRAMES_LIMIT,
                             f"the idle page asks for {idle} animation frames a second: more than one frame loop is running")

    def test_modes_themes_and_zoom_in_every_engine(self):
        """Simple/Advanced x Dark/Light x zoom 70/100/130 in each engine: the page starts as saved and view switching leaks nothing."""
        problems, ran = [], []
        for name, _browser in self.engines():
            ran.append(name)
            medians = []
            for layout, theme, zoom in MATRIX:
                where = f"{name} {layout} {theme} zoom {zoom}"
                page, events = self.open_app(1440, 900, engine=name, cfg={"layout": layout, "theme": theme, "zoom": zoom})
                start = page.evaluate(STATE_JS)
                for key, want in (("layout", layout), ("theme", theme), ("zoom", str(zoom))):
                    if start[key] != want:
                        problems.append(f"{where}: saved {key} {want}, but the page started with {start[key]}")
                if abs(start["uiScale"] - 1.5 * zoom / 100) > 0.01:
                    problems.append(f"{where}: the interface scale is {start['uiScale']}, not {1.5 * zoom / 100}")
                for hit in page.evaluate(HIT_JS):
                    if not hit["ok"] and hit["w"] > 0:
                        problems.append(f"{where}: the {hit['view']} tab is covered by {hit['on']}")
                times, wrong, before, after = self.timed_switches(page, 2 * len(VIEWS))
                medians.append(median(times))
                problems += [f"{where}: {w}" for w in wrong]
                problems += [f"{where}: {leak}" for leak in self.leaks(before, after)]
                problems += [f"{where}: {e}" for e in events]
                if p95(times) >= P95_LIMIT_MS or median(times) >= MEDIAN_LIMIT_MS:
                    problems.append(f"{where}: view switching is slow: {[round(t) for t in times]}")
                print(f"\n{where}: p95 {p95(times):.0f} ms, median {median(times):.0f} ms, max {max(times):.0f} ms; "
                      f"page elements {before['nodes']} -> {after['nodes']}; listeners {before['listeners']} -> "
                      f"{after['listeners']}; timers {before['timers']} -> {after['timers']}")
                page.context.close()
            print(f"\n{name}: median view switch across {len(MATRIX)} starts {median(medians):.0f} ms")
        self.assertIn("chromium", ran, "Chromium did not run")
        self.assertTrue(self.srv.alive(), "the app server stopped:\n" + self.srv.log_text())
        self.assertEqual(problems, [], "\n".join(problems[:60]))

    def test_top_menus_open_on_screen_and_close_on_escape_in_every_engine(self):
        problems = []
        for name, _browser in self.engines():
            for cfg in MENU_STARTS:
                zoom = f"{cfg['layout']} {cfg['zoom']}" if cfg else "as first opened"
                page, events = self.open_app(1440, 900, engine=name, cfg=cfg)
                menus = page.evaluate(MENUS_JS)
                self.assertGreaterEqual(len(menus), 8, f"{name} zoom {zoom}: only {len(menus)} top-bar menus are shown: {menus}")
                if cfg is None:
                    self.assertIn("btnAssistantMenu", [m["id"] for m in menus], f"{name}: the Assistant menu is not in the top bar")
                for m in menus:
                    where = f"{name} zoom {zoom} {m['id']}"
                    page.locator("#" + m["id"]).click(timeout=5000)
                    page.wait_for_timeout(250)
                    if m["id"] == "btnAssistantMenu":
                        # its list is fetched after it opens and is wider than "Loading…": measure the finished menu
                        try:
                            page.wait_for_function("(id) => { const p = document.getElementById(id); return !!p && !/Loading/.test(p.textContent || '')"
                                                   " && p.querySelectorAll('button').length > 0; }", arg=m["pop"], timeout=8000)
                        except Exception:
                            problems.append(f"{where}: the list of AI programs never arrived")
                        page.wait_for_timeout(150)
                    info = page.evaluate(MENU_INFO_JS, m["pop"])
                    if info.get("missing") or info.get("hidden"):
                        problems.append(f"{where}: clicking the button did not open its menu")
                    elif not info["items"]:
                        problems.append(f"{where}: the menu opened with no commands")
                    else:
                        if info["off"]:
                            problems.append(f"{where}: {info['off']} of {info['items']} commands are off screen "
                                            f"(menu {info['rect']}, window {info['window']})")
                        elif info["boxOff"]:
                            problems.append(f"{where}: the menu runs off the window (menu {info['rect']}, window {info['window']})")
                        if info["covered"]:
                            problems.append(f"{where}: {info['covered']} of {info['items']} commands are under something else")
                    page.keyboard.press("Escape")
                    try:
                        page.wait_for_function("(id) => { const p = document.getElementById(id); return !p || p.hidden; }",
                                               arg=m["pop"], timeout=2000)
                    except Exception:
                        problems.append(f"{where}: Escape did not close the menu")
                        page.mouse.click(5, 890)
                        page.wait_for_timeout(200)
                    if page.get_attribute("#" + m["id"], "aria-expanded") == "true":
                        problems.append(f"{where}: the menu closed but its button still says it is open")
                problems += [f"{name} zoom {zoom}: {e}" for e in events]
                print(f"\n{name} zoom {zoom}: {len(menus)} top-bar menus opened and closed: {', '.join(m['id'] for m in menus)}")
                page.context.close()
        self.assertEqual(problems, [], "\n".join(problems[:60]))


# One visible control: is it a real button, and is it the thing a click at its middle would land on?
BTN_JS = """
(sel) => Array.from(document.querySelectorAll(sel)).filter((b) => !b.hidden && b.getBoundingClientRect().width > 0).map((b) => {
  const r = b.getBoundingClientRect(), cs = getComputedStyle(b);
  const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return { id: b.id, tag: b.tagName, type: b.getAttribute('type'), cls: Array.from(b.classList), text: b.textContent.trim().slice(0, 40),
           bg: cs.backgroundColor, cursor: cs.cursor, radius: parseFloat(cs.borderTopLeftRadius) || 0,
           rect: [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)],
           onTop: !!e && (e === b || b.contains(e)),
           under: e ? (e.tagName.toLowerCase() + (e.id ? '#' + e.id : '')) : 'nothing' };
})
"""

ASSISTANT_JS = """
() => { const el = document.getElementById('assistant'), cs = getComputedStyle(el), r = el.getBoundingClientRect();
  return { display: cs.display, w: Math.round(r.width), h: Math.round(r.height), cls: document.getElementById('app').className.trim().split(/\\s+/) }; }
"""

# Do two boxes share any area? (the import progress card and the setup card live in the same corner)
OVERLAP_JS = """
([a, b]) => { const x = document.querySelector(a), y = document.querySelector(b);
  if (!x || !y) return { missing: !x ? a : b };
  const p = x.getBoundingClientRect(), q = y.getBoundingClientRect();
  const w = Math.min(p.right, q.right) - Math.max(p.left, q.left), h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
  return { area: w > 0 && h > 0 ? Math.round(w * h) : 0, a: [Math.round(p.left), Math.round(p.top), Math.round(p.right), Math.round(p.bottom)],
           b: [Math.round(q.left), Math.round(q.top), Math.round(q.right), Math.round(q.bottom)], window: [innerWidth, innerHeight] }; }
"""


class _FakeSupport:
    """Stands in for /api/daw/support (the real one talks to the support service): a session that can be started,
    checked and ended, and that counts what the page asks for."""

    def __init__(self, active=False):
        self.active, self.mode, self.left = active, "24h", 86400
        self.polls, self.bugs, self.actions = 0, [], []

    def status(self):
        if self.active:
            self.left -= 90         # the time left is shown in minutes: every answer shows a new one
        return {"ok": True, "active": self.active, "code": "ABCD1234", "display_code": "ABCD-1234", "mode": self.mode,
                "expires_in": self.left if self.active else 0, "pending_hotfix": None, "has_backup": False,
                "latest_backup": None, "error": ""}

    def handle(self, route):
        req = route.request
        if req.method == "POST":
            body = json.loads(req.post_data or "{}")
            act = body.get("action") or "status"
            self.actions.append(act)
            if act == "open":
                self.active, self.mode, self.left = True, body.get("mode") or "15m", 86400
            elif act == "close":
                self.active = False
            elif act == "poll":
                self.polls += 1
            elif act == "bug":
                self.bugs.append(body.get("message"))
        route.fulfill(status=200, content_type="application/json", body=json.dumps(self.status()))


class _FakeImport:
    """Stands in for /api/daw/import: a job whose progress checks answer what the test says (running, a 502, done)."""

    def __init__(self):
        self.mode, self.pct, self.fails, self.checks = "run", 20, 0, 0

    def handle(self, route):
        req = route.request
        if req.method == "POST":
            return route.fulfill(status=200, content_type="application/json",
                                 body=json.dumps({"job": "j1", "state": "running", "name": "My Song", "mode": "full", "pct": 2}))
        if "job=" not in req.url:
            return route.fulfill(status=200, content_type="application/json", body=json.dumps({"state": "idle"}))
        self.checks += 1
        if self.mode == "fail":
            self.fails += 1
            return route.fulfill(status=502, content_type="text/html", body="<h1>502 Bad Gateway</h1>")
        if self.mode == "done":
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(
                {"job": "j1", "state": "done", "name": "My Song", "mode": "full", "summary": "8 tracks, 42 clips",
                 "session": "/tmp/My Song/My Song.ardour"}))
        route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"job": "j1", "state": "running", "name": "My Song", "mode": "full", "pct": self.pct, "total": 8,
             "elapsed_s": 12, "detail": "Reading track 3 of 8"}))


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed (pip install playwright)")
class StartScreenAssistantLiveHelpAndImport(unittest.TestCase):
    """The start screen, the Assistant's minimize button, Live Help and the import progress card, in each engine."""

    setUpClass = classmethod(BrowserChaosAndPerf.setUpClass.__func__)
    tearDownClass = classmethod(BrowserChaosAndPerf.tearDownClass.__func__)
    engine = classmethod(BrowserChaosAndPerf.engine.__func__)
    engines = BrowserChaosAndPerf.engines

    def open_page(self, engine, prefs=None, engine_found=False, support=None, imports=None, demo=True, size=(1440, 900)):
        """A fresh page on /daw/. prefs: saved panel settings. engine_found: answer as a computer with the engine
        installed and no session open (the start screen with Import / Open / New). demo: go on to the demo song."""
        ctx = self.engine(engine).new_context(viewport={"width": size[0], "height": size[1]})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        seed = "".join(f"try {{ localStorage.setItem('hx.pref.{k}', '{json.dumps(v)}'); }} catch (e) {{}}" for k, v in (prefs or {}).items())
        page.add_init_script(INIT.replace("null; /*__CFG__*/", "null;") + seed)
        if engine_found:
            def state(route):
                resp = route.fetch()
                data = resp.json()
                data.update(binary="/opt/hypnomix/hypnomix-engine", state="stopped", session=None, new=None, connected=False,
                            error="", available=True)
                route.fulfill(response=resp, json=data)
            page.route("**/api/daw/state*", state)
        if support is not None:
            page.route("**/api/daw/support*", support.handle)
        if imports is not None:
            page.route("**/api/daw/import*", imports.handle)
        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => window.HX && HX.setView && HX.toggleDock && document.getElementById('asMinBtn')", timeout=30000)
        page.wait_for_timeout(1500)
        if demo:
            page.locator("#noEngine button", has_text="demo song").first.click()
            page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
            page.wait_for_timeout(800)
        return page

    def test_start_screen_buttons_are_real_and_a_popup_assistant_stays_off_them(self):
        for name, _browser in self.engines():
            support = _FakeSupport(active=True)       # a 24-hour Live Help session carried over from the last run
            page = self.open_page(name, prefs={"asFloating": True}, engine_found=True, support=support, demo=False)
            page.wait_for_selector("#btnIntroImport", timeout=10000)
            hero = {b["id"]: b for b in page.evaluate(BTN_JS, "#noEngine .noeng-hero > *")}
            self.assertEqual(sorted(hero), ["btnIntroImport", "btnIntroNew", "btnIntroOpen"], f"{name}: {hero}")
            imp = hero["btnIntroImport"]
            # "Import Project" was an unstyled <div>: 'primary noeng-hero-btn' (a space) gave the builder no match
            self.assertEqual(imp["tag"], "BUTTON", f"{name}: Import Project is a <{imp['tag'].lower()}>, not a button")
            self.assertEqual(imp["type"], "button", name)
            for cls in ("btn", "primary", "noeng-hero-btn"):
                self.assertIn(cls, imp["cls"], f"{name}: Import Project has classes {imp['cls']}")
            self.assertIn("Import Project", imp["text"], name)
            ref = page.evaluate("""() => { const b = HX.h('button.btn.primary', { type: 'button' }, 'x'); document.getElementById('noEngineBtns').append(b);
                const cs = getComputedStyle(b); const out = { bg: cs.backgroundColor, cursor: cs.cursor }; b.remove(); return out; }""")
            self.assertEqual(imp["bg"], ref["bg"], f"{name}: Import Project is not painted as the primary button")
            self.assertNotIn(imp["bg"], ("rgba(0, 0, 0, 0)", "transparent"), name)
            self.assertNotEqual(imp["bg"], hero["btnIntroOpen"]["bg"], f"{name}: the primary button should stand out from Open Project")
            self.assertEqual(imp["cursor"], hero["btnIntroOpen"]["cursor"], name)
            heights = {b["rect"][3] - b["rect"][1] for b in hero.values()}
            self.assertLessEqual(max(heights) - min(heights), 1, f"{name}: the three start buttons differ in height: {hero}")
            # every button of the start screen is a button that a click reaches
            every = page.evaluate(BTN_JS, "#noEngineBtns button, #noEngineBtns .noeng-hero > *, #noEngineBtns .noeng-sub-row > *")
            self.assertGreaterEqual(len(every), 5, f"{name}: {every}")
            self.assertEqual([b for b in every if b["tag"] != "BUTTON"], [], name)
            self.assertEqual([f"{b['text']} is under {b['under']}" for b in every if not b["onTop"]], [], name)
            # the pop-up Assistant left open last time is locked on this screen, so it must not be drawn over it
            a = page.evaluate(ASSISTANT_JS)
            self.assertIn("as-floating", a["cls"], f"{name}: the saved pop-up window was not restored: {a}")
            self.assertEqual(a["display"], "none", f"{name}: the locked pop-up Assistant is drawn over the start screen: {a}")
            # Live Help is on: its pill is on this screen too (the status bar is covered here), and reachable
            page.wait_for_selector("#hxLiveHelpPill", state="visible", timeout=5000)
            pill = page.evaluate(BTN_JS, "#hxLiveHelpPill")[0]
            self.assertEqual((pill["tag"], pill["onTop"]), ("BUTTON", True), f"{name}: {pill}")
            self.assertIn("is-floating", pill["cls"], f"{name}: {pill}")
            self.assertLessEqual(pill["rect"][3], 900, name)
            for b in every:
                apart = pill["rect"][2] <= b["rect"][0] or b["rect"][2] <= pill["rect"][0] or pill["rect"][3] <= b["rect"][1] or b["rect"][3] <= pill["rect"][1]
                self.assertTrue(apart, f"{name}: the Live Help pill {pill['rect']} is on top of {b['text']} {b['rect']}")
            # into the demo song: the pop-up window is back, its minimize button works, and the pill is in the status bar
            page.locator("#noEngineBtns button", has_text="Try Demo").click(timeout=5000)
            page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
            page.wait_for_timeout(600)
            a = page.evaluate(ASSISTANT_JS)
            self.assertEqual(a["display"], "flex", f"{name}: the pop-up Assistant did not come back with the session: {a}")
            self.assertGreater(a["w"] * a["h"], 40000, f"{name}: {a}")
            page.locator("#asMinBtn").click(timeout=5000)
            page.wait_for_timeout(250)
            a = page.evaluate(ASSISTANT_JS)
            self.assertEqual((a["display"], a["w"], a["h"]), ("none", 0, 0), f"{name}: minimize left the pop-up Assistant on screen: {a}")
            pill = page.evaluate(BTN_JS, "footer.status > #hxLiveHelpPill")
            self.assertEqual(len(pill), 1, f"{name}: with a session open the Live Help pill belongs in the status bar")
            self.assertEqual((pill[0]["onTop"], "is-floating" in pill[0]["cls"]), (True, False), f"{name}: {pill}")
            page.context.close()

    def test_assistant_minimize_button_hides_it_in_every_window_mode(self):
        for name, _browser in self.engines():
            for mode in ("docked", "floating", "ai-float"):
                where = f"{name} {mode}"
                page = self.open_page(name, prefs={"asFloating": True} if mode == "floating" else None)
                if mode == "ai-float":
                    page.evaluate("document.getElementById('app').classList.add('ai-float')")
                    page.wait_for_timeout(150)
                before = page.evaluate(ASSISTANT_JS)
                self.assertEqual(before["display"], "flex", f"{where}: {before}")
                self.assertGreater(before["w"] * before["h"], 10000, f"{where}: {before}")
                page.locator("#asMinBtn").click(timeout=5000)        # a real click: fails if the button is covered
                page.wait_for_timeout(250)
                after = page.evaluate(ASSISTANT_JS)
                self.assertEqual((after["display"], after["w"], after["h"]), ("none", 0, 0),
                                 f"{where}: the minimize button left the Assistant on screen: {after}")
                self.assertIn("dock-min", after["cls"], where)
                self.assertNotIn("ai-float", after["cls"], where)
                page.locator("#togAssistant").click(timeout=5000)    # "Ask AI" in the status bar brings it back
                page.wait_for_timeout(300)
                back = page.evaluate(ASSISTANT_JS)
                self.assertEqual(back["display"], "flex", f"{where}: Ask AI did not bring the Assistant back: {back}")
                self.assertGreater(back["w"] * back["h"], 10000, f"{where}: {back}")
                page.context.close()

    def test_live_help_one_dialog_keeps_the_note_enter_sends_and_the_pill_reopens_it(self):
        probe = """() => document.getElementById('app').classList.contains('dock-min')"""
        for name, _browser in self.engines():
            support = _FakeSupport()
            page = self.open_page(name, support=support)
            self.assertEqual(page.locator("#hxLiveHelpPill:visible").count(), 0, f"{name}: a Live Help pill with no session on")
            # asked for three times (Help menu, shortcut, pill…): one dialog
            page.evaluate("() => { HX.openRemoteSupportDialog(); HX.openRemoteSupportDialog(); HX.openRemoteSupportDialog(); }")
            page.wait_for_selector(".hx-support-ov .hx-support-start:not([hidden])", timeout=5000)
            self.assertEqual(page.locator(".hx-support-ov").count(), 1, f"{name}: Remote Support dialogs stacked up")
            self.assertTrue(page.evaluate("HX.modalOpen()"), f"{name}: the open dialog does not block page shortcuts")
            self.assertTrue(page.evaluate("() => document.querySelector('.hx-support-ov').contains(document.activeElement)"),
                            f"{name}: the keyboard is not in the dialog")
            # a page shortcut (show / hide the Assistant) does nothing behind it
            state = page.evaluate(probe)
            page.keyboard.press("Control+Alt+KeyA")
            page.wait_for_timeout(200)
            self.assertEqual(page.evaluate(probe), state, f"{name}: a page shortcut ran behind the Remote Support dialog")
            page.locator(".hx-support-ov button", has_text="Start 24-Hr Live Help").click()
            page.wait_for_selector(".hx-support-ov .hx-support-active:not([hidden])", timeout=5000)
            self.assertIn("ABCD-1234", page.locator(".hx-support-ov").inner_text(), name)
            note = page.locator(".hx-support-ov input.hx-support-note")
            self.assertTrue(page.evaluate("() => document.activeElement === document.querySelector('.hx-support-note')"),
                            f"{name}: after starting a session the cursor should be in the bug note")
            # half a note, then the 4-second check comes round (twice): the same box, the same text, the same cursor
            page.keyboard.type("The import stops at 40 perc")
            page.evaluate("() => { document.querySelector('.hx-support-note').__same = 1; }")
            label0 = page.evaluate("() => document.querySelector('.hx-support-active').textContent")
            polls0 = support.polls
            page.evaluate("() => { HX.openRemoteSupportDialog(); HX.openRemoteSupportDialog(); }")     # must not add a second checker
            page.wait_for_timeout(9000)
            polls = support.polls - polls0
            self.assertGreaterEqual(polls, 1, f"{name}: the 4-second check did not run")
            self.assertLessEqual(polls, 3, f"{name}: {polls} checks in 9 s: more than one checker is running")
            self.assertEqual(page.locator(".hx-support-ov").count(), 1, name)
            kept = page.evaluate("""() => { const n = document.querySelector('.hx-support-note');
                return { value: n.value, same: n.__same === 1, focused: document.activeElement === n, caret: n.selectionStart,
                         label: document.querySelector('.hx-support-active').textContent }; }""")
            self.assertEqual(kept["value"], "The import stops at 40 perc", f"{name}: the 4-second check wiped the half-typed note")
            self.assertTrue(kept["same"], f"{name}: the note box was rebuilt by the 4-second check")
            self.assertTrue(kept["focused"], f"{name}: the 4-second check took the cursor out of the note")
            self.assertEqual(kept["caret"], len("The import stops at 40 perc"), name)
            self.assertNotEqual(kept["label"], label0, f"{name}: the time left did not update in place")
            # Enter sends it
            page.keyboard.type("ent")
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.querySelector('.hx-support-note').value === ''", timeout=5000)
            self.assertEqual(support.bugs, ["The import stops at 40 percent"], name)
            self.assertEqual(page.locator(".hx-support-ov").count(), 1, f"{name}: Enter closed the dialog")
            page.keyboard.press("Enter")                                  # an empty note sends nothing
            page.wait_for_timeout(200)
            self.assertEqual(len(support.bugs), 1, name)
            self.assertEqual(note.count(), 1, name)
            # closed: the pill says Live Help is still on, in the status bar, and opens the dialog again
            page.keyboard.press("Escape")
            page.wait_for_selector(".hx-support-ov", state="detached", timeout=3000)
            self.assertFalse(page.evaluate("HX.modalOpen()"), name)
            pill = page.evaluate(BTN_JS, "footer.status > #hxLiveHelpPill")
            self.assertEqual(len(pill), 1, f"{name}: no Live Help pill in the status bar while a session is on")
            self.assertEqual((pill[0]["tag"], pill[0]["onTop"]), ("BUTTON", True), f"{name}: {pill}")
            self.assertIn("Live Help", pill[0]["text"], name)
            clipped = page.evaluate("() => { const p = document.getElementById('hxLiveHelpPill'); return p.scrollWidth > p.clientWidth + 2; }")
            self.assertFalse(clipped, f"{name}: the pill's text is cut off")
            # the shortcut that did nothing behind the dialog works again now (so the check above was a real one)
            page.keyboard.press("Control+Alt+KeyA")
            page.wait_for_timeout(300)
            self.assertNotEqual(page.evaluate(probe), state, f"{name}: the page shortcut used as a probe does nothing at all")
            polls1 = support.polls
            page.wait_for_timeout(4600)
            self.assertEqual(support.polls, polls1, f"{name}: the closed dialog went on checking every 4 seconds")
            page.locator("#hxLiveHelpPill").click(timeout=5000)
            page.wait_for_selector(".hx-support-ov .hx-support-active:not([hidden])", timeout=5000)
            self.assertEqual(page.locator(".hx-support-ov").count(), 1, name)
            # Disconnect: back to the two Start buttons, and no pill once the dialog is closed
            page.locator(".hx-support-ov button", has_text="Disconnect").click()
            page.wait_for_selector(".hx-support-ov .hx-support-start:not([hidden])", timeout=5000)
            self.assertTrue(page.evaluate("() => document.querySelector('.hx-support-ov').contains(document.activeElement)"), name)
            page.locator(".hx-support-ov button", has_text="Close").click()
            page.wait_for_selector(".hx-support-ov", state="detached", timeout=3000)
            self.assertEqual(page.locator("#hxLiveHelpPill:visible").count(), 0, f"{name}: the pill stayed after Disconnect")
            page.context.close()

    def test_import_progress_survives_failed_checks_and_never_covers_the_setup_card(self):
        run = """(path) => { window.__imp = null;
            HX.importProject(path, false, { mode: 'full', ask: false }).then((v) => { window.__imp = { ok: v }; }, (e) => { window.__imp = { err: String(e && e.message || e) }; }); }"""
        bar = """() => { const b = document.getElementById('hxImportBar'); if (!b) return null;
            const r = b.getBoundingClientRect();
            return { hidden: b.hidden, shown: !b.hidden && r.width > 0 && r.height > 0, role: b.getAttribute('role'), now: Number(b.getAttribute('aria-valuenow')),
                     min: b.getAttribute('aria-valuemin'), max: b.getAttribute('aria-valuemax'), label: b.getAttribute('aria-label'),
                     waiting: b.classList.contains('is-waiting'), detail: b.querySelector('.hx-import-prog-detail').textContent,
                     meta: b.querySelector('.hx-import-prog-meta').textContent,
                     rect: [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)] }; }"""
        for name, _browser in self.engines():
            imp = _FakeImport()
            page = self.open_page(name, imports=imp)
            # the setup card of the same corner: the real one when the page shows it, else one put where it goes
            page.evaluate("""() => { const b = document.getElementById('su-banner');
                if (b && !b.hidden && b.getBoundingClientRect().width > 0) return;
                if (b) b.remove();
                const f = document.createElement('div'); f.id = 'su-banner';
                f.style.cssText = 'position:fixed;right:16px;bottom:42px;z-index:48;width:340px;height:132px;background:#223';
                document.body.append(f); }""")
            page.evaluate("() => { HX._importPollMs = 300; }")
            page.evaluate(run, "/tmp/My Song.als")
            page.wait_for_function("() => { const b = document.getElementById('hxImportBar'); return !!b && !b.hidden && Number(b.getAttribute('aria-valuenow')) >= 3; }", timeout=10000)
            b0 = page.evaluate(bar)
            self.assertEqual((b0["role"], b0["min"], b0["max"]), ("progressbar", "0", "100"), f"{name}: {b0}")
            self.assertIn("My Song", b0["label"], f"{name}: {b0}")
            self.assertIn(f"{b0['now']}%", b0["meta"], f"{name}: the spoken value and the shown value differ: {b0}")
            self.assertIn("Reading track 3 of 8", b0["detail"], name)
            over = page.evaluate(OVERLAP_JS, ["#hxImportBar", "#su-banner"])
            self.assertEqual(over.get("area"), 0, f"{name}: the import progress card covers the setup card: {over}")
            self.assertGreaterEqual(over["a"][1], 0, f"{name}: the lifted card left the window: {over}")
            self.assertLessEqual(over["a"][3], over["b"][1], f"{name}: the progress card should sit above the setup card: {over}")
            # three progress checks in a row fail (HTTP 502): the card stays and says it is still trying
            imp.mode = "fail"
            page.wait_for_function("() => document.getElementById('hxImportBar').classList.contains('is-waiting')", timeout=8000)
            page.wait_for_timeout(1300)
            self.assertGreaterEqual(imp.fails, 2, f"{name}: only {imp.fails} failed checks so far")
            b1 = page.evaluate(bar)
            self.assertTrue(b1["shown"], f"{name}: a failed progress check hid the import card: {b1}")
            self.assertIn("Still importing", b1["detail"], f"{name}: {b1}")
            self.assertIsNone(page.evaluate("window.__imp"), f"{name}: the import was given up after {imp.fails} failed checks")
            self.assertLessEqual(imp.fails, 5, f"{name}: this step needs the import still inside its five tries")
            # the next check answers: on it goes, from where it was
            imp.mode, imp.pct = "run", 60
            page.wait_for_function("() => !document.getElementById('hxImportBar').classList.contains('is-waiting')", timeout=8000)
            page.wait_for_function("(n) => Number(document.getElementById('hxImportBar').getAttribute('aria-valuenow')) > n", arg=b0["now"], timeout=15000)
            b2 = page.evaluate(bar)
            self.assertTrue(b2["shown"], f"{name}: {b2}")
            self.assertIn("Reading track 3 of 8", b2["detail"], name)
            # the setup card is closed: the progress card comes back down to its corner
            page.evaluate("() => document.getElementById('su-banner').remove()")
            page.wait_for_function("() => innerHeight - document.getElementById('hxImportBar').getBoundingClientRect().bottom < 60", timeout=5000)
            # done: the bar goes, the result is offered
            imp.mode = "done"
            page.wait_for_selector(".hx-confirm", timeout=8000)
            self.assertIn("Imported My Song", page.locator(".hx-confirm").inner_text(), name)
            self.assertTrue(page.evaluate(bar)["hidden"], f"{name}: the progress card is still up after the import finished")
            page.locator(".hx-confirm button", has_text="Not now").click()
            page.wait_for_function("() => window.__imp !== null", timeout=5000)
            self.assertEqual(page.evaluate("window.__imp"), {"ok": "/tmp/My Song/My Song.ardour"}, name)
            # a connection that stays down: given up after six checks in a row, said plainly, and the card goes
            imp.mode, imp.fails = "fail", 0
            page.evaluate("() => { HX._importPollMs = 30; }")
            page.evaluate(run, "/tmp/My Song.als")
            page.wait_for_function("() => window.__imp !== null", timeout=15000)
            res = page.evaluate("window.__imp")
            self.assertIn("lost contact with the import", res.get("err", ""), f"{name}: {res}")
            self.assertEqual(imp.fails, 6, f"{name}: gave up after {imp.fails} failed checks, not six")
            self.assertTrue(page.evaluate(bar)["hidden"], name)
            page.context.close()


if __name__ == "__main__":
    unittest.main()
