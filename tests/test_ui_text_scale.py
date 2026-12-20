"""Tests for UI Zoom (100% default = --ui-scale 1.5, 70%–130% in 10% steps -> 1.05–1.95) in both HypnoMix and HypnoMix Studio."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from hypnomix.app.ui import PAGE
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
NODE = shutil.which("node")


class TestUiTextScale(unittest.TestCase):
    def test_daw_index_has_prepaint_script_and_zoom_bootstrap(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="btnScale"', html)
        self.assertIn('id="btnZoom"', html)
        self.assertIn('id="btnZoomVal"', html)
        self.assertIn("hx.uiZoom", html)
        self.assertIn("hx_ui_scale", html)
        self.assertIn("document.documentElement.dataset.scale", html)
        self.assertIn("sc = 'xlarge'", html)
        self.assertIn("1.5 * (clampedPct / 100)", html)

    def test_daw_css_defines_150_default_and_legacy_scales_without_touching_track_height(self):
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        self.assertIn("--ui-scale: 1.5;", css)
        self.assertIn(':root[data-scale="comfortable"] { --ui-scale: 1.15; }', css)
        self.assertIn(':root[data-scale="compact"] { --ui-scale: 1; }', css)
        self.assertIn(':root[data-scale="large"] { --ui-scale: 1.3; }', css)
        self.assertIn(':root[data-scale="xlarge"] { --ui-scale: 1.5; }', css)
        # Base readability bumped: --fs-xs >= 11px, --fs-s >= 12px, --fs-m >= 13px
        m_s = re.search(r"--fs-s:\s*calc\((\d+(?:\.\d+)?)px\s*\*\s*var\(--ui-scale\)\)", css)
        self.assertIsNotNone(m_s)
        self.assertGreaterEqual(float(m_s.group(1)), 12.0)
        # Does not touch --tr-h
        self.assertNotIn("--tr-h", css)

    def test_daw_js_wires_70_to_130_zoom_and_storage_sync(self):
        js = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("HX.setScale", js)
        self.assertIn("HX.setUiZoomPct", js)
        self.assertIn("HX.getUiZoomPct", js)
        self.assertNotIn("HX.cycleScale", js)
        self.assertNotIn("HX.stepScale", js)
        self.assertNotIn("#btnScale", js)
        self.assertIn("hx.uiZoom", js)
        self.assertIn("hx_ui_scale", js)
        self.assertIn("addEventListener('storage'", js)

        themes_js = (DAW / "js" / "themes.js").read_text(encoding="utf-8")
        self.assertIn("slider.min = '70'", themes_js)
        self.assertIn("slider.max = '130'", themes_js)
        self.assertIn("slider.step = '10'", themes_js)
        self.assertIn("[70, 80, 90, 100, 110, 120, 130]", themes_js)

        settings_js = (DAW / "js" / "settings.js").read_text(encoding="utf-8")
        self.assertIn("min: '70', max: '130', step: '10'", settings_js)

    @unittest.skipUnless(NODE, "node is needed to verify zoom math")
    def test_zoom_pct_to_css_scale_mapping_70_to_130(self):
        # Extract the exact pctToCssScale formula from app.js and verify every 10% step
        js = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        m = re.search(r"const pctToCssScale = ([^;]+);", js)
        self.assertIsNotNone(m)
        script = f"""
const pctToCssScale = {m.group(1)};
const out = {{}};
for (const p of [70, 80, 90, 100, 110, 120, 130]) out[p] = pctToCssScale(p);
console.log(JSON.stringify(out));
"""
        proc = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=_timeouts.scaled(10), encoding="utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual(got, {
            "70": 1.05,
            "80": 1.2,
            "90": 1.35,
            "100": 1.5,
            "110": 1.65,
            "120": 1.8,
            "130": 1.95,
        })

    def test_shortcuts_list_no_cmd_plus_minus_ui_size_keys(self):
        js = (DAW / "js" / "shortcuts.js").read_text(encoding="utf-8")
        self.assertNotIn("'Mod+0'", js)
        self.assertNotIn("'Mod+-'", js)
        self.assertNotIn("Increase UI text", js)
        self.assertIn("'UI size: Comfortable or Compact', keys: 'Preferences'", js)

    def test_main_app_ui_has_preferences_scale_and_no_header_zoom(self):
        self.assertIn("--ui-scale:1.5", PAGE)
        self.assertIn(":root[data-scale=comfortable]{--ui-scale:1.15}", PAGE)
        self.assertIn(":root[data-scale=compact]{--ui-scale:1}", PAGE)
        self.assertIn(":root[data-scale=xlarge]{--ui-scale:1.5}", PAGE)
        self.assertNotIn('id="btnScale"', PAGE)
        self.assertNotIn("function stepScale(", PAGE)
        self.assertNotIn("function cycleScale(", PAGE)
        self.assertIn('id="pf-scale"', PAGE)
        self.assertIn("100% (Default)", PAGE)
        for pct in (70, 80, 90, 100, 110, 120, 130):
            self.assertIn(f"{pct}%", PAGE)
        self.assertIn("hx.uiZoom", PAGE)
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
