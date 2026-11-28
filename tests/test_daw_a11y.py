"""Keyboard accessibility checks for HypnoMix Studio:
- Every <button> in index.html has an accessible name (aria-label, title, or text).
- Top bar focus order follows visual order (viewTabs -> transport -> top-right) with no positive tabindex.
- Every dialog / popover (including the Mixer colour popover) closes on Escape and labels its swatches.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DAW = ROOT / "hypnomix" / "app" / "daw"


class TestDawA11y(unittest.TestCase):
    def setUp(self):
        self.html = (DAW / "index.html").read_text(encoding="utf-8")

    def test_every_index_button_has_accessible_name(self):
        btns = re.findall(r"<button\b([^>]*)>(.*?)</button>", self.html, re.S)
        self.assertGreater(len(btns), 0)
        unnamed = []
        for attrs, inner in btns:
            text = re.sub(r"<[^>]+>", "", inner).strip()
            if "aria-label=" not in attrs and "title=" not in attrs and not text:
                unnamed.append(attrs.strip())
        self.assertEqual(unnamed, [], f"buttons without accessible name: {unnamed}")

    def test_topbar_focus_order_and_no_positive_tabindex(self):
        self.assertIsNone(re.search(r'tabindex="[1-9]', self.html), "positive tabindex breaks natural Tab order")
        i_views = self.html.index('id="viewTabs"')
        i_trans = self.html.index('id="transport"')
        i_right = self.html.index('class="top-right"')
        self.assertLess(i_views, i_trans)
        self.assertLess(i_trans, i_right)

    def test_escape_handlers_present_for_help_and_mixer_popover(self):
        app_js = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        mixer_js = (DAW / "js" / "mixer.js").read_text(encoding="utf-8")
        self.assertIn("e.key === 'Escape'", app_js)
        self.assertIn("e.key === 'Escape'", mixer_js)
        self.assertIn("'aria-label': 'Colour ' + c", mixer_js)
        self.assertIn('first.focus()', mixer_js)
        self.assertIn('a.focus()', mixer_js)


if __name__ == "__main__":
    unittest.main()
