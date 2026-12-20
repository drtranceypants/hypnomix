"""v1.0.4 product decisions from the 1.0.3 QA pass: Crop Clip trims only, monitoring says In / Auto / Off everywhere,
Turnaround has its own fill timeline, and the phone layout wraps the status bar and the Arrange tools row."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


class Crop(unittest.TestCase):
    def test_crop_is_a_trim_with_one_undo_step(self):
        js = read("hypnomix", "app", "daw", "js", "arrange.js")
        a = js.index("HX.cropClip = function")
        body = js[a:js.index("HX.quantizeSelectedClip = function", a)]
        self.assertIn("param: 'regionTrim'", body)
        self.assertNotIn("consolidateClip", body)           # no render, no new file, no rename
        self.assertEqual(body.count("HX.commit("), 1)       # one undo step
        self.assertIn("'Crop to Selection' : 'Crop Clip'", js)


class Monitoring(unittest.TestCase):
    def test_record_tab_uses_the_mixer_words_and_values(self):
        js = read("hypnomix", "app", "daw", "js", "record.js")
        self.assertIn("['input', 'auto', 'disk'].map", js)
        self.assertIn("m === 'auto' ? 'Auto' : m === 'input' ? 'In' : 'Off'", js)
        self.assertNotIn("'Disk')", js)
        self.assertIn("MON_LABELS = { input: 'In', auto: 'Auto', disk: 'Off' }", read("hypnomix", "app", "daw", "js", "cue_monitor.js"))

    def test_docs_use_the_new_words(self):
        rec = read("hypnomix", "app", "wiki", "articles", "31-record.html")
        self.assertIn("<b>In</b>, <b>Auto</b>, or <b>Off</b>", rec)
        self.assertNotIn("<b>Disk</b>", rec)
        self.assertIn("In / Auto / Off", read("docs", "APP.md"))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TurnaroundTimeline(unittest.TestCase):
    def windows(self, params):
        sv = read("hypnomix", "app", "daw", "js", "stock_visualizers.js")
        b = read("hypnomix", "app", "daw", "js", "browser.js")
        presets = b[b.index("TA.PRESET_SETTINGS = {"):b.index("TA.nextFill")]
        src = ("global.window = {}; global.document = {}; global.HX = window.HX = {}; HX.turnaround = {};"
               + presets.replace("TA.PRESET_SETTINGS", "HX.turnaround.PRESET_SETTINGS") + sv
               + "\nconsole.log(JSON.stringify(HX.stockVis.turnaroundWindows({params: %s}, 0, 16)));" % json.dumps(params))
        out = subprocess.run(["node"], input=src, capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30), check=True).stdout
        return json.loads(out)

    def test_custom_settings_place_the_fills_and_grow_them(self):
        r = self.windows([{"n": "Phrase", "v": 4}, {"n": "Where", "v": 8}, {"n": "Grow (2x / 4x)", "v": 1}])
        self.assertEqual([(w["startBar"], w["endBar"], w["grown"]) for w in r["windows"]],
                         [(3.5, 4, 0), (7, 8, 1), (11.5, 12, 0), (14, 16, 2)])

    def test_a_preset_replaces_the_phrase_and_where(self):
        r = self.windows([{"n": "Preset", "v": 5}, {"n": "Phrase", "v": 1}])      # Trance Lift: every 8 bars, 16 steps, grow
        self.assertEqual((r["phrase"], r["where"], r["grow"]), (8, 16, True))
        self.assertEqual([(w["startBar"], w["endBar"]) for w in r["windows"]], [(7, 8), (14, 16)])

    def test_offset_shifts_the_phrases(self):
        r = self.windows([{"n": "Phrase", "v": 4}, {"n": "Where", "v": 16}, {"n": "Grow (2x / 4x)", "v": 0}, {"n": "Offset", "v": 2}])
        self.assertEqual([w["endBar"] for w in r["windows"]], [6, 10, 14])

    def test_the_device_gets_its_own_panel_not_the_entrancers(self):
        sv = read("hypnomix", "app", "daw", "js", "stock_visualizers.js")
        self.assertIn("return 'turnaround';", sv)
        self.assertIn("case 'turnaround': impl = setupTurnaroundVisualizer", sv)
        self.assertIn("if (key === lastKey) return;", sv)       # repaints only when something moved


class PhoneLayout(unittest.TestCase):
    def test_status_bar_and_arrange_tools_wrap_on_a_phone(self):
        css = read("hypnomix", "app", "daw", "css", "app.css")
        block = css[css.index("@media (max-width: 600px) {\n  :root { --browser-w: 0px; --dock-w: 0px;"):]
        block = block[:block.index("/* the hypnomix app around the DAW view")]
        self.assertIn(".arr-top .arr-tools.hx-single-row { flex-wrap: wrap !important;", block)
        self.assertIn("footer.status, .status { flex-wrap: wrap;", block)
        self.assertIn(".status .panel-toggles { flex: 1 1 100%;", block)
        self.assertIn(".app.as-bottom-dock {", block)           # the dock layout no longer squeezes the view to nothing


if __name__ == "__main__":
    unittest.main()
