"""Tests for UI Size (Comfortable default, Compact option in Preferences) in both the main HypnoMix app and HypnoMix Studio."""

from pathlib import Path
import re
import unittest

from hypnomix.app.ui import PAGE

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"


class TestUiTextScale(unittest.TestCase):
    def test_daw_index_has_prepaint_script_and_no_topbar_zoom_button(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="btnScale"', html)
        self.assertIn("hx_ui_scale", html)
        self.assertIn("document.documentElement.dataset.scale", html)
        self.assertIn("sc = 'xlarge'", html)

    def test_daw_css_defines_comfortable_default_and_compact_without_touching_track_height(self):
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn("--ui-scale: 1.45;", css)
        self.assertIn(':root[data-scale="comfortable"] { --ui-scale: 1.15; }', css)
        self.assertIn(':root[data-scale="compact"] { --ui-scale: 1; }', css)
        self.assertIn(':root[data-scale="xlarge"] { --ui-scale: 1.45; }', css)
        # Base readability bumped: --fs-xs >= 11px, --fs-s >= 12px, --fs-m >= 13px
        m_s = re.search(r"--fs-s:\s*calc\((\d+(?:\.\d+)?)px\s*\*\s*var\(--ui-scale\)\)", css)
        self.assertIsNotNone(m_s)
        self.assertGreaterEqual(float(m_s.group(1)), 12.0)
        # Does not touch --tr-h
        self.assertNotIn("--tr-h", css)

    def test_daw_js_wires_scale_storage_sync_without_cmd_zoom_shortcuts(self):
        js = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("HX.setScale", js)
        self.assertNotIn("HX.cycleScale", js)
        self.assertNotIn("HX.stepScale", js)
        self.assertNotIn("#btnScale", js)
        self.assertIn("hx_ui_scale", js)
        self.assertIn("addEventListener('storage'", js)

    def test_shortcuts_list_no_cmd_plus_minus_ui_size_keys(self):
        js = (DAW / "js" / "shortcuts.js").read_text(encoding="utf-8")
        self.assertNotIn("'Mod+0'", js)
        self.assertNotIn("'Mod+-'", js)
        self.assertNotIn("Increase UI text", js)
        self.assertIn("'UI size: Comfortable or Compact', keys: 'Preferences'", js)

    def test_main_app_ui_has_preferences_scale_and_no_header_zoom(self):
        self.assertIn("--ui-scale:1.45", PAGE)
        self.assertIn(":root[data-scale=comfortable]{--ui-scale:1.15}", PAGE)
        self.assertIn(":root[data-scale=compact]{--ui-scale:1}", PAGE)
        self.assertIn(":root[data-scale=xlarge]{--ui-scale:1.45}", PAGE)
        self.assertNotIn('id="btnScale"', PAGE)
        self.assertNotIn("function stepScale(", PAGE)
        self.assertNotIn("function cycleScale(", PAGE)
        self.assertIn('id="pf-scale"', PAGE)
        self.assertIn("Extra Large (145%, Default)", PAGE)
        self.assertIn("Compact", PAGE)
        self.assertIn("hx_ui_scale", PAGE)
        self.assertIn("document.documentElement.dataset.scale", PAGE)
        self.assertIn("function setScale(", PAGE)

    def test_docs_and_wiki_document_ui_size(self):
        daw_wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        app_wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-app.html").read_text(encoding="utf-8")
        app_doc = (ROOT / "docs" / "APP.md").read_text(encoding="utf-8")
        self.assertIn("Comfortable", daw_wiki)
        self.assertIn("Compact", daw_wiki)
        self.assertIn("Comfortable", app_wiki)
        self.assertIn("hx_ui_scale", app_doc)


if __name__ == "__main__":
    unittest.main()
