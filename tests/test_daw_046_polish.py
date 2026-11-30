"""0.4.6 DAW polish: readable sizes, gear-theme contrast tokens, lit toolbar buttons, DJ pads on screen."""
import re
import unittest
from pathlib import Path

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"
CSS = {p.name: p.read_text(encoding="utf-8") for p in (DAW / "css").glob("*.css")}
APP = CSS["app.css"]


class Polish046(unittest.TestCase):
    def test_no_text_below_floor(self):
        # Dense labels use --fs-2xs (10.5 px x scale); fixed 8-10 px text was unreadable at Compact.
        tiny = re.compile(r"font(?:-size)?:[^;{}]*?(?<![\d.])(?:[0-9](?:\.\d+)?|10(?:\.[0-4]\d*)?)px")
        for name, text in CSS.items():
            for m in tiny.finditer(text):
                self.fail(f"{name}: text below the 10.5 px floor: {m.group(0)!r}")

    def test_floor_token(self):
        self.assertIn("--fs-2xs: calc(10.5px * var(--ui-scale))", APP)

    def test_gear_themes_own_text_colours(self):
        for theme in ("analog", "club", "neon", "retro"):
            block = re.findall(r'\.view-dj\[data-dj-theme="%s"\][^{]*\{([^}]*)\}' % theme, APP)
            self.assertTrue(any("--tx0" in b or "--acc" in b for b in block), theme)
        retro = re.search(r'\.view-dj\[data-dj-theme="retro"\] \{\s*--tx0: (#[0-9a-f]{6})', APP)
        self.assertIsNotNone(retro)

    def test_lit_toolbar_buttons_use_ink(self):
        # v1: back to the v0.4.5 look (owner, 2026-11-30): a lit toolbar button is accent text on a quiet fill, never solid accent
        self.assertRegex(APP, r"\.arr-tools button\.on \{[^}]*color: var\(--acc\);")
        self.assertNotRegex(APP, r"\.arr-tools button\.on \{[^}]*background: var\(--acc\);")
        js = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        self.assertNotIn("S.ui.snap ? 'var(--acc)'", js)  # inline accent text on an accent button = invisible

    def test_dj_pads_pinned_and_peek_compact(self):
        self.assertIn(".view-dj > .dj-panel:has(> .dj-pads) { position: sticky;", APP)
        self.assertIn("@media (max-height: 900px)", APP)

    def test_library_scrolls_inside_sidebar(self):
        self.assertRegex(APP, r"\.br-cats \{[^}]*overflow-y: auto")


if __name__ == "__main__":
    unittest.main()
