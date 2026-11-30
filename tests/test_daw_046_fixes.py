import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"


class TestDaw046Fixes(unittest.TestCase):
    def test_a1_a4_a5_dj_mode_preview_midi_persist_and_pointer_capture(self):
        src = (DAW / "js" / "dj.js").read_text(encoding="utf-8")
        self.assertIn("Preview only: audio not connected yet", src)
        self.assertNotIn("fetch('/api/daw/entrancer'", src)
        self.assertIn("hx_dj_midimap", src)
        self.assertIn("setPointerCapture", src)
        self.assertIn("onpointercancel", src)
        self.assertIn("onlostpointercapture", src)

    def test_a2_engine_status_unhides_when_text_set(self):
        src = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("HX.setEngineStatus", src)
        self.assertIn("es.hidden = !(msg && String(msg).trim())", src)

    def test_a3_legacy_scale_mapping_and_shortcuts(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        css = (DAW / "css" / "app.css").read_text(encoding="utf-8")
        js = (DAW / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("normal: 'compact'", html)
        self.assertIn("xl: 'large'", html)
        self.assertIn(':root[data-scale="comfortable"] { --ui-scale: 1.15; }', css)
        self.assertIn(':root[data-scale="large"] { --ui-scale: 1.3; }', css)
        self.assertIn("const order = ['compact', 'comfortable', 'large']", js)

    def test_a8_consistent_version_query_and_b_no_inline_theme_style(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        for asset in ("css/app.css?v=0.4.6", "css/live.css?v=0.4.6", "css/tour.css?v=0.4.6",
                      "js/app.js?v=0.4.6", "js/dj.js?v=0.4.6", "js/browser.js?v=0.4.6",
                      "js/assistant.js?v=0.4.6", "js/mixer.js?v=0.4.6", "js/arrange.js?v=0.4.6"):
            self.assertIn(asset, html)
        self.assertIn('class="tbtn with-label" id="btnTheme"', html)

    def test_c_ableton_transport_buttons_exist_with_tooltips(self):
        html = (DAW / "index.html").read_text(encoding="utf-8")
        for bid in ("btnSessionRec", "btnOverdub", "btnAutoArm", "btnReenableAuto",
                    "btnBackToArr", "globalQuant", "topCountIn", "btnMidiMap", "btnKeyMap"):
            self.assertIn(f'id="{bid}"', html)
            idx = html.index(f'id="{bid}"')
            snippet = html[idx:idx + 220]
            self.assertIn("data-info=", snippet, bid)


if __name__ == "__main__":
    unittest.main()
