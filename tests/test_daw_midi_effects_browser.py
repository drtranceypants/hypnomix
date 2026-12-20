"""Tests for built-in MIDI Effects in the HypnoMix Studio Browser.

Verifies that all 7 built-in MIDI effects:
  Arpeggiator, Chord, Scale, Velocity, Note Length, Pitch, Humanize
are:
- registered in HX.midiFx.CATALOG and instantiable via HX.midiFx.createEffect / addEffect
- listed in HX.BROWSER.items.mfx with matching category count
- not wiped by live.js MOCK_ONLY when connected to the live engine
- wired in browser.js to add to the selected MIDI track
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)

EXPECTED_NAMES = [
    "Arpeggiator",
    "Chord",
    "Scale",
    "Velocity",
    "Note Length",
    "Pitch",
    "Humanize",
]
EXPECTED_TYPES = [
    "arpeggiator",
    "chord",
    "scale",
    "velocity",
    "note_length",
    "pitch",
    "humanize",
]


def _run_node(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout.strip())


class TestDawMidiEffectsBrowser(unittest.TestCase):
    def test_catalog_and_browser_list_all_seven_builtin_midi_effects(self):
        script = f"""
const fs = require('fs');
global.window = global;
global.HX = {{}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_fx.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/mock.js'))}, 'utf8'));
const mfxCat = HX.BROWSER.cats.find((c) => c.id === 'mfx');
console.log(JSON.stringify({{
  catalogNames: HX.midiFx.CATALOG.map((d) => d.name),
  catalogTypes: HX.midiFx.CATALOG.map((d) => d.type),
  browserItems: HX.BROWSER.items.mfx,
  browserCount: mfxCat ? mfxCat.n : null,
}}));
"""
        out = _run_node(script)
        self.assertEqual(out["catalogNames"], EXPECTED_NAMES)
        self.assertEqual(out["catalogTypes"], EXPECTED_TYPES)
        self.assertEqual(out["browserItems"], EXPECTED_NAMES)
        self.assertEqual(out["browserCount"], 7)

    def test_all_seven_midi_effects_can_be_instantiated_and_added_to_midi_track(self):
        script = f"""
const fs = require('fs');
global.window = global;
const emitted = [];
global.HX = {{ emit: (ev, id) => emitted.push([ev, id]) }};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_fx.js'))}, 'utf8'));
const track = {{ id: 't_midi_1', name: 'Keys', kind: 'midi', midiFx: [] }};
const created = HX.midiFx.CATALOG.map((def) => HX.midiFx.addEffect(track, def.type));
const sampleNotes = [{{ noteId: 'n1', t: 1.0, len: 0.5, pitch: 60, vel: 90, channel: 1 }}];
const humanized = HX.midiFx.applyHumanize(sampleNotes, {{ timing: 0.02, velocity: 10 }}, {{ rng: () => 0.75 }});
console.log(JSON.stringify({{
  createdNames: created.map((fx) => fx.name),
  createdTypes: created.map((fx) => fx.type),
  allEnabled: created.every((fx) => fx.enabled === true && typeof fx.id === 'string'),
  chainLength: track.midiFx.length,
  humanizedT: humanized[0].t,
  humanizedVel: humanized[0].vel,
}}));
"""
        out = _run_node(script)
        self.assertEqual(out["createdNames"], EXPECTED_NAMES)
        self.assertEqual(out["createdTypes"], EXPECTED_TYPES)
        self.assertTrue(out["allEnabled"])
        self.assertEqual(out["chainLength"], 7)
        self.assertAlmostEqual(out["humanizedT"], 1.01, places=5)
        self.assertEqual(out["humanizedVel"], 95)

    def test_live_js_preserves_mfx_and_browser_js_activates_mfx(self):
        live_src = (ROOT / "js/live.js").read_text(encoding="utf-8")
        browser_src = (ROOT / "js/browser.js").read_text(encoding="utf-8")
        self.assertNotIn("'mfx'", live_src.split("MOCK_ONLY = [", 1)[1].split("];", 1)[0])
        self.assertIn("B.items.mfx = HX.midiFx.CATALOG.map", live_src)
        self.assertIn("if (k === 'mfx' && HX.midiFx)", browser_src)
        self.assertIn("HX.midiFx.addEffect(t, def.type)", browser_src)


if __name__ == "__main__":
    unittest.main()
