"""Every button has the same rounded corners, in every look (css/corners.css).

Buttons had 1 to 7 px corners, pills and square corners side by side. This opens each view in each DAW look and checks
every visible button, drop-down menu and chip: 5 px corners all round. Kept as they are on purpose: circles (the
Looper's record wheel, the microphone button, lights) and the arrangement's section cells, which tile edge to edge.

Browser test (Playwright); skipped without it, except in the CI browser job (HX_BROWSER_JOB=1).
"""
from __future__ import annotations

import unittest
from pathlib import Path

import tests.test_browser_chaos_and_perf_v170 as _chaos  # module import, so its test class is not collected here too

CSS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "css" / "corners.css"
INDEX = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "index.html"

CORNERS = r"""() => {
  const out = [];
  const sel = 'button, .btn, select, input[type=button], input[type=submit], .chip-btn, .ptog, .tog';
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8 || r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity === 0) continue;
    const drawn = (cs.backgroundColor !== 'rgba(0, 0, 0, 0)') || parseFloat(cs.borderTopWidth) > 0 || cs.boxShadow !== 'none';
    if (!drawn || el.getAttribute('role') === 'gridcell') continue;
    if (el.matches('.lp-wheel-btn, .as-voice-btn, .fl-rack-led, .led, .pg-h')) continue;   // drawn as circles on purpose
    const c = [cs.borderTopLeftRadius, cs.borderTopRightRadius, cs.borderBottomRightRadius, cs.borderBottomLeftRadius].map(parseFloat);
    if (Math.min(...c) >= Math.min(r.width, r.height) / 2 - 1 && Math.abs(r.width - r.height) <= 2) continue;   // a circle
    if (c.every((x) => Math.abs(x - 5) < 0.5)) continue;
    out.push((el.id ? '#' + el.id : el.tagName.toLowerCase() + '.' + String(el.className).trim().split(/\s+/).join('.'))
      + ' "' + (el.textContent || '').trim().slice(0, 16) + '" ' + c.join('/'));
  }
  return out;
}"""


class ButtonCornersSource(unittest.TestCase):
    def test_loaded_last_and_one_line_selector(self):
        html = INDEX.read_text(encoding="utf-8")
        links = [l for l in html.splitlines() if 'rel="stylesheet"' in l]
        self.assertIn("css/corners.css", links[-1], "corners.css must load after every look's stylesheet")
        css = CSS.read_text(encoding="utf-8")
        self.assertIn("--r-btn: 5px", css)
        # a line break between :is(...) and :not(...) is a descendant combinator: the rule then matches nothing
        rule = css[css.index(":is(button"):css.index("{", css.index(":is(button"))]
        self.assertNotIn("\n", rule.strip())


@unittest.skipUnless(_chaos.HAVE_PW or _chaos.REQUIRED, "Playwright is not installed (pip install playwright)")
class ButtonCornersBrowser(unittest.TestCase):
    setUpClass = classmethod(_chaos.BrowserChaosAndPerf.setUpClass.__func__)
    tearDownClass = classmethod(_chaos.BrowserChaosAndPerf.tearDownClass.__func__)
    open_app = _chaos.BrowserChaosAndPerf.open_app

    def test_every_look_every_view(self):
        page, _ = self.open_app(1440, 900)
        bad = {}
        for emu in page.evaluate("HX.emulator.EMULATORS.map((e) => e.id)"):
            page.evaluate(f"HX.emulator.set('{emu}')")
            page.wait_for_timeout(300)
            for view in ("arrange", "session", "mixer", "review", "dj", "looper", "modular"):
                page.evaluate(f"HX.setView('{view}')")
                page.wait_for_timeout(250)
                for b in page.evaluate(CORNERS):
                    bad.setdefault(f"{emu}/{view}", []).append(b)
        self.assertEqual(bad, {}, "buttons without the shared 5 px corners")


if __name__ == "__main__":
    unittest.main()
