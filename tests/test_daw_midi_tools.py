"""Tests for Piano Roll scales, transformations, and generators (r22-app-midi-tools).

Runs hypnomix/app/daw/js/midi_tools.js and pianoroll.js in Node to verify:
- Scale tables (all 7 modes + minor/major pentatonic, blues, harmonic minor, chromatic)
- Fold-to-scale visible rows and pitch snapping
- Exact note math for Strum, Arpeggiate, Chop, Velocity Ramp, Randomise Velocity,
  Humanize Timing (never quantises), Chords, Transpose in Scale, Rhythm, and Seed
- Undo labels and single midi_note_edit batch per transformation
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)


def _run_node(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout.strip())


BASE_JS = f"""
const fs = require('fs');
global.window = global;
global.HX = {{}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_tools.js'))}, 'utf8'));
const MT = global.HX.midiTools;
"""


class TestDawMidiTools(unittest.TestCase):
    def test_scales_fold_and_snap(self):
        out = _run_node(BASE_JS + """
const expectedScales = [
  'major','dorian','phrygian','lydian','mixolydian','minor','locrian',
  'minor_pentatonic','major_pentatonic','blues','harmonic_minor','chromatic'
];
const missing = expectedScales.filter((s) => !MT.SCALES[s]);
const cMajOct4 = MT.scalePitches(0, 'major', 60, 71);
const snapCs = MT.snapPitchToScale(61, 0, 'major');
const trUp = MT.transposePitchInScale(60, 2, 0, 'major');
const parsed = MT.parseSongKeyScale({ songCard: { key: 'A', scale: 'Minor' } });
console.log(JSON.stringify({ missing, cMajOct4, snapCs, trUp, parsed }));
""")
        self.assertEqual(out["missing"], [])
        self.assertEqual(out["cMajOct4"], [60, 62, 64, 65, 67, 69, 71])
        self.assertEqual(out["snapCs"], 60)
        self.assertEqual(out["trUp"], 64)
        self.assertEqual(out["parsed"], {"root": 9, "scaleId": "minor"})

    def test_transformations_math(self):
        out = _run_node(BASE_JS + """
const chord = [
  { noteId: 'n1', t: 0, len: 2, pitch: 60, vel: 80, channel: 1 },
  { noteId: 'n2', t: 0, len: 2, pitch: 64, vel: 80, channel: 1 },
  { noteId: 'n3', t: 0, len: 2, pitch: 67, vel: 80, channel: 1 },
];
const strummed = MT.strum(chord, { direction: 'up', ms: 50, tempo: 120 });
const arped = MT.arpeggiate(chord, { order: 'up', rate: 0.5, gate: 0.8 });
const chopped = MT.chop([chord[0]], { parts: 4 });
const ramped = MT.velocityRamp(chord, { from: 40, to: 100 });
const fixedRng = () => 0.5;
const randVel = MT.velocityRandomize(chord, { min: 60, max: 100, rng: fixedRng });
const unquant = [{ noteId: 'u1', t: 0.137, len: 0.5, pitch: 60, vel: 90, channel: 1 }];
const humanized = MT.humanizeTiming(unquant, { ms: 5, tempo: 120, rng: () => 1.0 });
const chorded = MT.chords([chord[0]], { mode: 'triad', root: 0, scaleId: 'major' });
const transposed = MT.transposeScale(chord, { steps: 1, root: 0, scaleId: 'major' });
console.log(JSON.stringify({
  strumTimes: strummed.notes.map((n) => Number(n.t.toFixed(4))),
  strumEdits: strummed.edits.length,
  strumLabel: strummed.label,
  arpPitches: arped.notes.map((n) => n.pitch),
  chopCount: chopped.notes.length,
  chopLen: chopped.notes[0].len,
  rampVels: ramped.notes.map((n) => n.vel),
  randVels: randVel.notes.map((n) => n.vel),
  humanT: humanized.notes[0].t,
  chordPitches: chorded.notes.map((n) => n.pitch),
  trPitches: transposed.notes.map((n) => n.pitch),
}));
""")
        # At 120 BPM, 50 ms = 0.1 beat
        self.assertEqual(out["strumTimes"], [0.0, 0.1, 0.2])
        self.assertEqual(out["strumEdits"], 2)
        self.assertEqual(out["strumLabel"], "Strum notes")
        self.assertEqual(out["arpPitches"], [60, 64, 67, 60])
        self.assertEqual(out["chopCount"], 4)
        self.assertAlmostEqual(out["chopLen"], 0.5)
        self.assertEqual(out["rampVels"], [40, 70, 100])
        self.assertEqual(out["randVels"], [80, 80, 80])
        # 0.137 + 5ms at 120bpm (0.01 beat) = 0.147 (not quantised to 0.125 or 0.25!)
        self.assertAlmostEqual(out["humanT"], 0.147, places=4)
        self.assertEqual(out["chordPitches"], [60, 64, 67])
        self.assertEqual(out["trPitches"], [62, 65, 69])

    def test_generators(self):
        out = _run_node(BASE_JS + """
const rhy = MT.generateRhythm({ steps: 16, pulses: 4, pitch: 36, stepLen: 0.25 });
const seed = MT.generateSeed({ count: 6, root: 0, scaleId: 'minor_pentatonic', minPitch: 60, maxPitch: 72, rng: () => 0.25 });
const allInScale = seed.notes.every((n) => MT.inScale(n.pitch, 0, 'minor_pentatonic'));
console.log(JSON.stringify({
  rhyCount: rhy.notes.length,
  rhyTimes: rhy.notes.map((n) => n.t),
  seedCount: seed.notes.length,
  allInScale,
}));
""")
        self.assertEqual(out["rhyCount"], 4)
        self.assertEqual(out["seedCount"], 6)
        self.assertTrue(out["allInScale"])

    def test_pianoroll_commits_one_batch_with_label(self):
        out = _run_node(f"""
const fs = require('fs');
const commits = [];
global.window = global;
global.performance = {{ now: () => 0 }};
global.requestAnimationFrame = () => {{}};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{ addEventListener() {{}} }};
const clip = {{
  id: 'r1', kind: 'midi', start: 0, len: 4,
  notes: [
    {{ noteId: 'a', t: 0, len: 1, pitch: 60, vel: 80, channel: 1 }},
    {{ noteId: 'b', t: 0, len: 1, pitch: 64, vel: 80, channel: 1 }},
  ],
}};
global.HX = {{
  S: {{ session: {{ tempo: 120, sig: [4, 4] }}, ui: {{ clipId: 'r1', trackId: 't1', zoom: 16 }} }},
  on() {{}}, emit() {{}}, onFrame() {{}}, toast() {{}}, css: () => '#888',
  findClip: () => ({{ track: {{ id: 't1' }}, clip }}),
  commit(label, ops) {{ commits.push({{ label, count: ops.length, param: ops[0].param, editsLen: (ops[0].after.edits || []).length }}); return Promise.resolve(); }},
}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_tools.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/pianoroll.js'))}, 'utf8'));
HX.pianoRoll.state.scaleRoot = 0;
HX.pianoRoll.state.scaleId = 'major';
HX.pianoRoll.applyMidiTool('velocityRamp', {{ from: 50, to: 110 }});
HX.pianoRoll.applyMidiTool('transposeScale', {{ steps: 1 }});
console.log(JSON.stringify(commits));
""")
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0], {"label": "Velocity ramp", "count": 1, "param": "midiNotes", "editsLen": 2})
        self.assertEqual(out[1], {"label": "Transpose in scale", "count": 1, "param": "midiNotes", "editsLen": 2})

    def test_pianoroll_add_only_refusal_gating_and_fold(self):
        out = _run_node(f"""
const fs = require('fs');
const commits = [], toasts = [];
global.window = global;
global.performance = {{ now: () => 0 }};
global.requestAnimationFrame = () => {{}};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{ addEventListener() {{}} }};
const clip = {{
  id: 'r1', kind: 'midi', start: 0, len: 4,
  notes: [
    {{ noteId: 'a', t: 0, len: 1, pitch: 60, vel: 80, channel: 1 }},
    {{ noteId: 'b', t: 1, len: 1, pitch: 64, vel: 80, channel: 1 }},
  ],
}};
let tools = [];
global.HX = {{
  S: {{ session: {{ tempo: 120, sig: [4, 4] }}, ui: {{ clipId: 'r1', trackId: 't1', zoom: 16 }} }},
  on() {{}}, emit() {{}}, onFrame() {{}}, toast(m) {{ toasts.push(m); }}, css: () => '#888',
  mcp: {{ has: (n) => !tools.length || tools.includes(n) }},
  findClip: () => ({{ track: {{ id: 't1' }}, clip }}),
  commit(label, ops) {{ commits.push({{ label, param: ops[0].param, after: ops[0].after }}); return Promise.resolve(); }},
}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_tools.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/pianoroll.js'))}, 'utf8'));
const PR = HX.pianoRoll;
PR.state.scaleRoot = 0;
PR.state.scaleId = 'major';
PR.applyMidiTool('chords', {{ mode: 'triad' }});
const chop = PR.applyMidiTool('chop', {{ parts: 2 }});
const arp = PR.applyMidiTool('arpeggiate', {{ order: 'up', rate: 0.25, gate: 0.8 }});
tools = ['midi_note_list', 'midi_note_edit'];
const gated = {{ chords: PR.midiToolAvailable('chords'), ramp: PR.midiToolAvailable('velocityRamp'), chop: PR.midiToolAvailable('chop') }};
const nBefore = commits.length;
const blocked = PR.applyMidiTool('generateSeed', {{ count: 4 }});
PR.state.foldToScale = true;
const vp = PR.visiblePitches();
console.log(JSON.stringify({{
  commits: commits.map((c) => ({{ label: c.label, param: c.param,
    keep: c.after.notes.map((n) => n.noteId).filter((id) => id === 'a' || id === 'b'),
    addedIds: (c.after.added || []).map((n) => n.noteId), addedPitches: (c.after.added || []).map((n) => n.pitch) }})),
  chop, arp, toasts, gated, blockedCommits: commits.length - nBefore, blocked,
  vpLen: vp.length, vpAllInScale: vp.every((p) => HX.midiTools.inScale(p, 0, 'major')),
}}));
""")
        self.assertEqual(len(out["commits"]), 1)
        ch = out["commits"][0]
        self.assertEqual(ch["label"], "Add chords")
        self.assertEqual(ch["param"], "midiNotesImport")
        self.assertEqual(ch["keep"], ["a", "b"])                 # add-only keeps every existing note
        self.assertEqual(ch["addedPitches"], [64, 67, 67, 71])
        self.assertEqual(len(set(ch["addedIds"])), 4)          # each new note gets its own id
        self.assertTrue(all(ch["addedIds"]))
        self.assertTrue(out["chop"]["refused"])                 # replace tools refuse (import only adds)
        self.assertTrue(out["arp"]["refused"])
        self.assertEqual(len(out["toasts"]), 2)
        self.assertEqual(out["gated"], {"chords": False, "ramp": True, "chop": False})
        self.assertIsNone(out["blocked"])
        self.assertEqual(out["blockedCommits"], 0)
        self.assertEqual(out["vpLen"], 75)                      # C major rows in 0..127
        self.assertTrue(out["vpAllInScale"])


if __name__ == "__main__":
    unittest.main()
