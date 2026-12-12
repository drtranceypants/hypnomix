"""Tune & Align panel: its height can be dragged (and set with the arrow keys), is remembered, double-click resets it;
a failed analysis shows its message instead of throwing (the busy state read the notes before there were any).

Browser test (Playwright); skipped without it, except in the CI browser job (HX_BROWSER_JOB=1).
"""
from __future__ import annotations

import unittest

import tests.test_browser_chaos_and_perf_v170 as _chaos  # module import, so its test class is not collected here too

HEIGHT = "(() => [Math.round(document.querySelector('#taPanel').getBoundingClientRect().height), parseInt(getComputedStyle(document.querySelector('.app')).paddingBottom, 10)])()"


@unittest.skipUnless(_chaos.HAVE_PW or _chaos.REQUIRED, "Playwright is not installed (pip install playwright)")
class TuneAlignPanelHeight(unittest.TestCase):
    setUpClass = classmethod(_chaos.BrowserChaosAndPerf.setUpClass.__func__)
    tearDownClass = classmethod(_chaos.BrowserChaosAndPerf.tearDownClass.__func__)
    open_app = _chaos.BrowserChaosAndPerf.open_app

    def test_failed_analysis_shows_its_message_and_the_panel_resizes(self):
        page, _ = self.open_app(1920, 1080)
        res = page.evaluate("HX.tuneAlign.openFile({ name: 'Lead Vocal', kind: 'audio', path: '/tmp/hx-no-such-dir/lead.wav' })"
                            ".then(() => 'ok', (e) => 'threw: ' + e.message)")
        self.assertEqual(res, "ok")
        self.assertTrue(page.evaluate("document.querySelector('#taPanel .ta-busy').hidden"), "the busy veil stays up after a failure")
        self.assertTrue(page.evaluate("document.querySelector('#taPanel .ta-status').textContent.trim().length > 0"),
                        "a failed analysis says why")

        h0, pad0 = page.evaluate(HEIGHT)
        self.assertEqual(h0, pad0, "the arrangement leaves room for the panel")
        self.assertGreater(h0, 460, "on a 1080p screen the panel is taller than the old 460 cap")
        b = page.locator("#taPanel .ta-grip").bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x, y - 120, steps=4); page.mouse.up()
        h1, pad1 = page.evaluate(HEIGHT)
        self.assertAlmostEqual(h1, h0 + 120, delta=3)
        self.assertEqual(h1, pad1)
        self.assertEqual(page.evaluate("localStorage.getItem('hx_ta_height')"), str(h1))
        page.locator("#taPanel .ta-grip").focus(); page.keyboard.press("ArrowDown")
        self.assertAlmostEqual(page.evaluate(HEIGHT)[0], h1 - 24, delta=2)
        page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x, 2, steps=4); page.mouse.up()
        self.assertLessEqual(page.evaluate(HEIGHT)[0], 1080 - 140, "the arrangement keeps some room")
        page.locator("#taPanel .ta-grip").dblclick()
        self.assertEqual(page.evaluate(HEIGHT)[0], h0)
        self.assertIsNone(page.evaluate("localStorage.getItem('hx_ta_height')"))


if __name__ == "__main__":
    unittest.main()
