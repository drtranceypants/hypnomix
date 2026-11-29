"""Tests for UI Text & Button Size / Scale in both the main HypnoMix app and HypnoMix Studio."""

from pathlib import Path
import re
import unittest

from hypnomix.app.ui import PAGE

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"


class TestUiTextScale(unittest.TestCase):
    def test_daw_index_has_scale_button_and_prepaint_script(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="btnScale"', html)
        self.assertIn("hx_ui_scale", html)
        self.assertIn("document.documentElement.dataset.scale", html)
        self.assertIn('aria-label="Text size: Normal (100%)"', html)
        # Button sits right beside btnTheme in the top bar
        self.assertLess(html.index('id="btnScale"'), html.index('id="btnTheme"'))

    def test_daw_css_defines_scale_tokens_without_touching_track_height(self):
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn("--ui-scale: 1;", css)
        self.assertIn(':root[data-scale="normal"] { --ui-scale: 1; }', css)
        self.assertIn(':root[data-scale="large"] { --ui-scale: 1.15; }', css)
        self.assertIn(':root[data-scale="xl"] { --ui-scale: 1.3; }', css)
        # Base readability bumped: --fs-xs >= 11px, --fs-s >= 12px, --fs-m >= 13px
        m_s = re.search(r"--fs-s:\s*calc\((\d+(?:\.\d+)?)px\s*\*\s*var\(--ui-scale\)\)", css)
        self.assertIsNotNone(m_s)
        self.assertGreaterEqual(float(m_s.group(1)), 12.0)
        # Does not touch --tr-h
        self.assertNotIn("--tr-h", css)

    def test_daw_js_wires_scale_cycle_and_storage_sync(self):
        js = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("HX.setScale", js)
        self.assertIn("HX.cycleScale", js)
        self.assertIn("hx_ui_scale", js)
        self.assertIn("#btnScale", js)
        self.assertIn("addEventListener('storage'", js)

    def test_main_app_ui_has_scale_controls_and_shared_storage_key(self):
        self.assertIn("--ui-scale:1", PAGE)
        self.assertIn(":root[data-scale=normal]{--ui-scale:1}", PAGE)
        self.assertIn(":root[data-scale=large]{--ui-scale:1.15}", PAGE)
        self.assertIn(":root[data-scale=xl]{--ui-scale:1.3}", PAGE)
        self.assertIn('id="btnScale"', PAGE)
        self.assertIn('id="pf-scale"', PAGE)
        self.assertIn("hx_ui_scale", PAGE)
        self.assertIn("document.documentElement.dataset.scale", PAGE)
        self.assertIn("function setScale(", PAGE)
        self.assertIn("function cycleScale(", PAGE)

    def test_docs_and_wiki_document_ui_text_scale(self):
        daw_wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        app_wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-app.html").read_text(encoding="utf-8")
        app_doc = (ROOT / "docs" / "APP.md").read_text(encoding="utf-8")
        self.assertIn("100% / 115% / 130%", daw_wiki)
        self.assertIn("100% / 115% / 130%", app_wiki)
        self.assertIn("hx_ui_scale", app_doc)


if __name__ == "__main__":
    unittest.main()
