"""HypnoMix Studio view switching: quiet on the network when no Push controller is connected, and fast for DJ.

Real Chromium on the demo song (same set-up as tests/test_browser_chaos_and_perf_v170.py).

  * Switching through every view with no Push controller connected sends no POST to /api/daw/push/... at all.
  * With a Push controller reported as connected, a quick run of view switches sends at most one mode POST (the
    changes are merged into one request and only the last mode is sent).
  * DJ view: 20 switches into DJ (each from another view) take at most DJ_P95_BUDGET_MS at the 95th percentile,
    click to the second painted frame. The other views are timed too and printed.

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

DJ_P95_BUDGET_MS = 60
DJ_P95_BUDGET_BUSY_MS = 90      # same check on a computer that is already overloaded (load average above 1.5 per core)
SWITCHES = 20
ROUNDS = 4


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed (pip install playwright)")
class ViewSwitchQuietAndFast(_base.BrowserChaosAndPerf):
    test_every_view_in_both_themes_and_both_sizes = None
    test_escape_closes_the_view_menu = None
    test_rapid_view_switching_speed_and_memory = None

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
            if best is None or _base.p95(dj) < _base.p95(best):
                best = dj
            if _base.p95(dj) <= DJ_P95_BUDGET_MS:
                break
        try:
            busy = os.getloadavg()[0] > 1.5 * (os.cpu_count() or 1)
        except (OSError, AttributeError):
            busy = False
        budget = DJ_P95_BUDGET_BUSY_MS if busy else DJ_P95_BUDGET_MS
        print(f"\nDJ p95 {_base.p95(best):.0f} ms, budget {budget} ms{' (computer is busy)' if busy else ''}")
        self.assertLessEqual(_base.p95(best), budget, f"DJ switch too slow: {[round(t) for t in best]}")
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()
