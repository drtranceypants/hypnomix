"""A note's chance is 0-100 % in the page and 0.0-1.0 in the engine (midi_note_edit refuses 1-100 as "Invalid
probability"). The page converts at the engine door: notes read back from the engine at 1.0 are 100 %, not "1%",
and a chance the page sends (an edit or an added note, single call or batch) reaches the engine as a fraction."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)

SCRIPT = f"""
const fs = require('fs');
global.window = global;
global.location = {{ protocol: 'http:', port: '8765' }};
global.performance = {{ now: () => 0 }};
global.HX = {{ log() {{}}, on() {{}}, emit() {{}} }};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/mcp.js'))}, 'utf8'));
const sent = [];
HX.mcp.rpc = async (method, params) => {{ sent.push(params); return {{ structuredContent: {{ ok: true }} }}; }};
(async () => {{
  await HX.mcp.call('midi_note_edit', {{ regionId: 'r1', edits: [{{ noteId: 1, probability: 40 }}, {{ noteId: 2, velocity: 90 }}],
                                         add: [{{ note: 60, probability: 100 }}] }}, {{ quiet: true }});
  await HX.mcp.call('track_set_fader_db', {{ id: 't', probability: 40 }}, {{ quiet: true }});
  console.log(JSON.stringify({{ sent }}));
}})();
"""

READ = f"""
const fs = require('fs');
const src = fs.readFileSync({json.dumps(str(ROOT / 'js/regions.js'))}, 'utf8');
const i = src.indexOf('HX.notesFromEngine = function');
let depth = 0, j = src.indexOf('{{', i);
for (let k = j; k < src.length; k++) {{ if (src[k] === '{{') depth++; else if (src[k] === '}}' && --depth === 0) {{ j = k + 1; break; }} }}
global.HX = {{}};
eval(src.slice(i, j));
const notes = HX.notesFromEngine({{ notes: [
  {{ noteId: 1, note: 60, velocity: 90, startRegionBeats: 0, lengthBeats: 1, probability: 1.0 }},
  {{ noteId: 2, note: 62, velocity: 90, startRegionBeats: 1, lengthBeats: 1, probability: 0.25 }},
  {{ noteId: 3, note: 64, velocity: 90, startRegionBeats: 2, lengthBeats: 1 }} ] }}, 8);
console.log(JSON.stringify(notes.map((n) => n.probability === undefined ? null : n.probability)));
"""


def node(script):
    exe = shutil.which("node")
    if not exe:
        raise unittest.SkipTest("node is not on PATH")
    r = subprocess.run([exe, "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
    if r.returncode != 0:
        raise AssertionError(r.stderr[-3000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


class NoteChanceEngineScale(unittest.TestCase):
    def test_reading_engine_notes_gives_percent(self):
        self.assertEqual(node(READ), [100, 25, None])

    def test_sending_a_chance_gives_the_engine_a_fraction(self):
        sent = node(SCRIPT)["sent"]
        edit = sent[0]["arguments"]
        self.assertEqual([e.get("probability") for e in edit["edits"]], [0.4, None])
        self.assertEqual(edit["add"][0]["probability"], 1)
        self.assertEqual(sent[1]["arguments"]["probability"], 40)      # other tools are left alone


if __name__ == "__main__":
    unittest.main()
