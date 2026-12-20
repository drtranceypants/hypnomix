"""v1.0.3 QA regressions (Session / DJ / Genre): one global launch quantize, scene buttons in engine mode,
saved MIDI clock state, clamped MIDI clock delay, Turnaround panel label, Genre FX program pills."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js"


def read(name):
    return (JS / name).read_text(encoding="utf-8")


def run_node(script):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node not installed")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", check=True, timeout=_timeouts.scaled(120))
    return json.loads(res.stdout.strip())


class GlobalLaunchQuantizeTests(unittest.TestCase):
    def test_labels_map_to_keys_and_both_selects_follow(self):
        out = run_node(
            f"""
            const tq = {{ value: '1 Bar' }};
            global.document = {{ getElementById: (id) => id === 'globalQuant' ? tq : null }};
            global.window = {{ HX: {{ S: {{ session: {{}} }} }} }};
            require({json.dumps(str(JS / 'launch.js'))});
            const HX = window.HX, L = HX.launch;
            /* HX.commit runs the store handler, as the real store does */
            HX.commit = (label, ops) => {{ ops.forEach((op) => HX.opHandlers[op.param].apply(op, op.after)); return Promise.resolve(); }};
            const r = {{}};
            r.keys = ['1 Bar', '1/4', '8 Bars', '1/32', 'None', 'beat', 'junk'].map(L.toQuantKey);
            L.setGlobalQuantize('1/4');            /* the transport select's label */
            r.afterLabel = L.getGlobalQuantize();
            r.tqAfterLabel = tq.value;
            L.setGlobalQuantize('8bars');          /* Session Q's key */
            r.afterKey = L.getGlobalQuantize();
            r.tqAfterKey = tq.value;
            tq.value = '1/32';
            L.setGlobalQuantize('1/32');
            r.after32 = L.getGlobalQuantize();
            r.tqAfter32 = tq.value;               /* left alone: 1/32 already means this key */
            L.setGlobalQuantize('junk');
            r.afterJunk = L.getGlobalQuantize();
            console.log(JSON.stringify(r));
            """
        )
        self.assertEqual(out["keys"], ["bar", "beat", "8bars", "thirtysecond", "none", "beat", None])
        self.assertEqual(out["afterLabel"], "beat")
        self.assertEqual(out["tqAfterLabel"], "1/4")
        self.assertEqual(out["afterKey"], "8bars")
        self.assertEqual(out["tqAfterKey"], "8 Bars")
        self.assertEqual(out["after32"], "thirtysecond")
        self.assertEqual(out["tqAfter32"], "1/32")
        self.assertEqual(out["afterJunk"], "thirtysecond")

    def test_settings_default_calls_the_real_setter(self):
        src = read("settings.js")
        self.assertNotIn("setGlobalQuant(", src)
        self.assertIn("HX.launch.setGlobalQuantize(QUANT_LABEL_TO_CODE[v] || 'bar')", src)


class SceneButtonsEngineModeTests(unittest.TestCase):
    def test_scene_buttons_wire_to_engine_and_demo_helpers(self):
        src = read("clips.js")
        self.assertNotIn("if (!S.scenes || engine) return;", src)
        self.assertNotIn("Capture Scene works in Demo mode only for now", src)
        self.assertNotIn("+ Scene works in Demo mode only for now", src)
        self.assertIn("HX.captureAndInsertScene", src)
        self.assertIn("HX.insertScene", src)


class MidiClockSettingsTests(unittest.TestCase):
    def test_saved_send_midi_clock_seeds_sync_state(self):
        src = read("settings.js")
        self.assertIn("function seedMidiClockFromSettings()", src)
        body = src[src.index("function applyServerAudioPayload"):src.index("async function postSettingsPatch")]
        self.assertIn("seedMidiClockFromSettings();", body)
        sync = read("sync.js")
        self.assertIn("clockPushed", sync)

    def test_delay_field_shows_clamped_value(self):
        src = read("settings.js")
        m = re.search(r"const v = Math\.max\(-500, Math\.min\(500, Number\(e\.target\.value\) \|\| 0\)\);\s*e\.target\.value = String\(v\);", src)
        self.assertIsNotNone(m)


class TurnaroundPanelLabelTests(unittest.TestCase):
    def test_turnaround_is_not_labelled_entrancer(self):
        src = read("stock_visualizers.js")
        start = src.index("function setupEntrancerVisualizer")
        body = src[start:start + 4000]
        self.assertIn("'TURNAROUND'", body)
        self.assertIn("Turnaround fill sweep", body)
        self.assertIn("amtWord + ' '", body)
        self.assertNotIn("'WASH ' +", body)


class GenreProgramPillTests(unittest.TestCase):
    def test_static_listed_once_and_pills_keep_class(self):
        src = read("genres.js")
        self.assertIn("hasStatic", src)
        self.assertIn(".slice(0, 8)", src)
        self.assertNotIn("class: progIdx()", src)
        self.assertIn("h('button.gen-pill' + (progIdx() === i ? '.active' : '')", src)
        data = read("genre_data.js")
        self.assertIn('"name": "Static"', data)


if __name__ == "__main__":
    unittest.main()
