"""HypnoMix Studio view switching: quiet on the network when no Push controller is connected, and fast for DJ.

Real Chromium on the demo song (same set-up as tests/test_browser_chaos_and_perf_v170.py).

  * Switching through every view with no Push controller connected sends no POST to /api/daw/push/... at all.
  * With a Push controller reported as connected, a quick run of view switches sends at most one mode POST (the
    changes are merged into one request and only the last mode is sent).
  * DJ view: 20 switches into DJ (each from another view) take a median of at most DJ_MEDIAN_BUDGET_MS,
    click to the second painted frame. The other views are timed too and printed.
  * Every view: switches into each view from each of the other six (every pair) stay within that view's budget
    (VIEW_MEDIAN_BUDGET_MS, scaled by load per core on a busy computer), and 50 switches leave the page element
    count and the JS heap where they were.

Run it with:  python -m unittest tests.test_daw_view_switch_quiet_and_fast_browser
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import test_browser_chaos_and_perf_v170 as _base  # noqa: E402

HAVE_PW, REQUIRED, VIEWS, SWITCH_JS = _base.HAVE_PW, _base.REQUIRED, _base.VIEWS, _base.SWITCH_JS

# Regression guards on the MEDIAN of the best round (a busy moment adds the odd 70 ms hiccup to a p95, a real slowdown
# moves the median). The p95 is printed, not asserted. Budgets are about 1.5x the medians on a quiet computer.
DJ_MEDIAN_BUDGET_MS = 72

def _med(xs):
    return sorted(xs)[len(xs) // 2]


SWITCHES = 20
ROUNDS = 4
# Median, click to the second painted frame, on a quiet computer (today: about 32 ms for most views, two frames
# are 33 ms by themselves; Mixer about 40-50, DJ about 48).
VIEW_MEDIAN_BUDGET_MS = {"arrange": 50, "session": 50, "review": 50, "looper": 50, "remix": 50, "mixer": 70, "dj": 72}
PAIR_SAMPLES = 4                # per (from, to) pair per round: 6 sources x 4 = 24 switches into each view
HEAP_GROWTH_LIMIT_MB = 12
NODE_GROWTH_PCT = 2


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed (pip install playwright)")
class ViewSwitchQuietAndFast(_base.BrowserChaosAndPerf):
    # inherit the server/browser set-up and open_app(); run only our own tests (the base class's run in its own
    # file: every one of them is turned off below the class, including tests added there later)

    def _watch_push_posts(self, page):
        posts = []
        page.on("request", lambda r: r.method == "POST" and "/api/daw/push" in r.url and posts.append(r.url))
        return posts

    def test_no_push_traffic_without_a_controller(self):
        page, events = self.open_app(1440, 900)
        posts = self._watch_push_posts(page)
        for _ in range(2):
            for v in VIEWS + ("controller", "arrange"):
                page.evaluate(SWITCH_JS if v != "controller" else "() => HX.setView('controller')", *([v] if v != "controller" else []))
                page.wait_for_timeout(60)
        page.wait_for_timeout(600)
        print(f"\npush POSTs with no controller: {len(posts)}")
        self.assertEqual(posts, [], "POSTs to /api/daw/push with no controller connected:\n" + "\n".join(posts))
        self.assertEqual(events, [])

    def test_push_posts_are_merged_when_a_controller_is_connected(self):
        page, events = self.open_app(1440, 900)
        posts = self._watch_push_posts(page)
        self.assertTrue(page.evaluate("() => !!(HX.push3 && HX.push3.setHardwareConnectedForTest)"),
                        "HX.push3.setHardwareConnectedForTest is missing")
        page.evaluate("() => HX.push3.setHardwareConnectedForTest(true)")
        page.evaluate("() => ['arrange', 'session', 'mixer', 'session', 'mixer', 'arrange', 'mixer'].forEach(v => HX.setView(v))")
        page.wait_for_timeout(900)
        mode_posts = [p for p in posts if p.endswith("/push/mode")]
        print(f"\npush mode POSTs for 7 quick switches with a controller: {len(mode_posts)}")
        self.assertLessEqual(len(mode_posts), 1, f"mode POSTs were not merged: {mode_posts}")
        self.assertEqual(events, [])

    def test_dj_view_switch_budget(self):
        page, events = self.open_app(1440, 900)
        page.evaluate("HX.setView('arrange')")
        page.wait_for_timeout(500)
        for v in VIEWS:                      # warm-up lap: first-open work is not switching
            page.evaluate(SWITCH_JS, v)
        page.evaluate(SWITCH_JS, "arrange")
        page.wait_for_timeout(500)
        # A busy computer adds the odd 70 ms hiccup to any view; a real slowdown shows in every round. Up to four
        # rounds of 20 switches: pass as soon as one round is within budget, report the best.
        best = None
        for rnd in range(ROUNDS):
            per_view = {v: [] for v in VIEWS}
            for i in range(SWITCHES):
                # DJ, then Arrange/Session/Mixer in turn, so every DJ visit is a fresh entry (not from Review, whose own
                # teardown would be counted as DJ's)
                for v in ("dj", ("arrange", "session", "mixer")[i % 3]):
                    per_view[v].append(page.evaluate(SWITCH_JS, v)["ms"])
                page.wait_for_timeout(120)
            dj = per_view["dj"]
            print(f"\nround {rnd + 1}: " + "; ".join(
                f"{v} p95 {_base.p95(xs):.0f} ms (median {sorted(xs)[len(xs) // 2]:.0f})" for v, xs in per_view.items() if xs))
            if best is None or _med(dj) < _med(best):
                best = dj
            if _med(dj) <= DJ_MEDIAN_BUDGET_MS * self._budget_scale():
                break
        scale = self._budget_scale()
        budget = DJ_MEDIAN_BUDGET_MS * scale
        print(f"\nDJ median {_med(best):.0f} ms (p95 {_base.p95(best):.0f}), budget {budget:.0f} ms{' (computer is busy)' if scale > 1 else ''}")
        self.assertLessEqual(_med(best), budget, f"DJ switch too slow: {[round(t) for t in best]}")
        self.assertEqual(events, [])

    def _budget_scale(self):
        """1 on a quiet computer; above 0.5 load average per core the budgets grow with load / cores (up to 8x),
        because every frame then takes that much longer to get its turn."""
        # GitHub's shared runners (CI=true there): 2x at least. On the 3-core macOS runner the same commit's medians went
        # from within budget (9:00 PM run) to 69-104 ms (9:51 PM run, 2026-12-19) with a quiet load average.
        # The Windows runners take 2.7 times as long as a laptop for every view (Arrange 57 ms here, 21 there, and DJ
        # 146 against 50, on 2026-12-25): 2.5x.
        floor = 1 if os.environ.get("GITHUB_ACTIONS") != "true" else 2.5 if sys.platform == "win32" else 2
        try:
            per_core = os.getloadavg()[0] / (os.cpu_count() or 1)
        except (OSError, AttributeError):
            return floor
        return max(floor, 1 if per_core <= 0.5 else min(8, per_core / 0.5))

    def test_every_view_switch_budget(self):
        """Every view, entered from every other view: median within the view's budget (best of ROUNDS)."""
        page, events = self.open_app(1440, 900)
        for v in VIEWS:                      # warm-up lap: first-open work is not switching
            page.evaluate(SWITCH_JS, v)
        page.evaluate(SWITCH_JS, "arrange")
        page.wait_for_timeout(500)
        best = {}
        for rnd in range(ROUNDS):
            per_view = {v: [] for v in VIEWS}
            for dest in VIEWS:
                for src in VIEWS:
                    if src == dest:
                        continue
                    for _ in range(PAIR_SAMPLES):
                        page.evaluate(SWITCH_JS, src)
                        page.wait_for_timeout(60)
                        per_view[dest].append(page.evaluate(SWITCH_JS, dest)["ms"])
            for v, xs in per_view.items():
                if v not in best or _med(xs) < _med(best[v]):
                    best[v] = xs
            print(f"\nround {rnd + 1}: " + "; ".join(
                f"{v} p95 {_base.p95(xs):.0f} (median {sorted(xs)[len(xs) // 2]:.0f})" for v, xs in per_view.items()))
            mult = self._budget_scale()
            if all(_med(best[v]) <= VIEW_MEDIAN_BUDGET_MS[v] * mult for v in VIEWS):
                break
        mult = self._budget_scale()
        slow = {v: round(_med(best[v])) for v in VIEWS if _med(best[v]) > VIEW_MEDIAN_BUDGET_MS[v] * mult}
        print("best-round p95 (not asserted): " + ", ".join(f"{v} {_base.p95(best[v]):.0f}" for v in VIEWS))
        print(f"\nbudgets x{mult:.1f}{' (computer is busy)' if mult > 1 else ''}: {VIEW_MEDIAN_BUDGET_MS}; over budget: {slow or 'none'}")
        self.assertEqual(slow, {}, f"view switches over budget (median ms): {slow}")
        self.assertEqual(events, [])

    def test_fifty_switches_do_not_grow_the_page(self):
        """50 switches around every view and back to Arrange: same element count, no JS heap growth."""
        page, events = self.open_app(1440, 900)
        cdp = page.context.new_cdp_session(page)

        def measure():
            page.evaluate(SWITCH_JS, "arrange")
            page.wait_for_timeout(600)
            cdp.send("HeapProfiler.collectGarbage")
            heap = cdp.send("Runtime.getHeapUsage")["usedSize"] / 1048576
            return page.evaluate("document.getElementsByTagName('*').length"), heap

        for v in VIEWS:
            page.evaluate(SWITCH_JS, v)
        measure()
        nodes0, heap0 = measure()
        order = list(VIEWS[1:]) + ["arrange"]
        for i in range(50):
            page.evaluate(SWITCH_JS, order[i % len(order)])
        nodes1, heap1 = measure()
        print(f"\n50 switches: page elements {nodes0} -> {nodes1}; JS heap {heap0:.1f} -> {heap1:.1f} MB")
        self.assertLessEqual(nodes1, nodes0 * (1 + NODE_GROWTH_PCT / 100), f"elements grew {nodes0} -> {nodes1}")
        self.assertLessEqual(heap1 - heap0, HEAP_GROWTH_LIMIT_MB, f"JS heap grew {heap0:.1f} -> {heap1:.1f} MB")
        self.assertEqual(events, [])



# The chaos file's tests run in that file. Listing three of them here by name let every test added there later run here
# again too (four more by 2.1.1, each in both engines on a Mac).
for _name in [n for n in dir(_base.BrowserChaosAndPerf) if n.startswith("test") and n not in ViewSwitchQuietAndFast.__dict__]:
    setattr(ViewSwitchQuietAndFast, _name, None)

if __name__ == "__main__":
    unittest.main()
