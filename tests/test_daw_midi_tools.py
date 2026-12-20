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
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)


def _run_node(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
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
const tresillo = MT.generateRhythm({ steps: 8, pulses: 3, pitch: 36, stepLen: 0.5 }).notes.map((n) => n.t);
const seed = MT.generateSeed({ count: 6, root: 0, scaleId: 'minor_pentatonic', minPitch: 60, maxPitch: 72, rng: () => 0.25 });
const allInScale = seed.notes.every((n) => MT.inScale(n.pitch, 0, 'minor_pentatonic'));
console.log(JSON.stringify({
  rhyCount: rhy.notes.length,
  rhyTimes: rhy.notes.map((n) => n.t),
  tresillo,
  seedCount: seed.notes.length,
  allInScale,
}));
""")
        self.assertEqual(out["rhyCount"], 4)
        # pulses start on the downbeat: 4 of 16 on each beat, 3 of 8 = x..x..x.
        self.assertEqual(out["rhyTimes"], [0, 1, 2, 3])
        self.assertEqual(out["tresillo"], [0, 1.5, 3])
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
        self.assertGreaterEqual(len(out["commits"]), 1)
        ch = out["commits"][0]
        self.assertEqual(ch["label"], "Add chords")
        self.assertEqual(ch["param"], "midiNotesImport")
        self.assertEqual(ch["keep"], ["a", "b"])                 # add-only keeps every existing note
        self.assertEqual(ch["addedPitches"], [64, 67, 67, 71])
        self.assertEqual(len(set(ch["addedIds"])), 4)          # each new note gets its own id
        self.assertTrue(all(ch["addedIds"]))
        self.assertFalse(out["chop"].get("refused", False))      # v1.4.0: atomic midi_note_edit enables chop & arp
        self.assertFalse(out["arp"].get("refused", False))
        self.assertEqual(out["gated"], {"chords": False, "ramp": True, "chop": True})
        self.assertIsNone(out["blocked"])
        self.assertEqual(out["blockedCommits"], 0)
        self.assertEqual(out["vpLen"], 75)                      # C major rows in 0..127
        self.assertTrue(out["vpAllInScale"])

    def test_seed_dedup_and_generator_ranges(self):
        out = _run_node(f"""
const fs = require('fs');
global.window = global;
global.performance = {{ now: () => 0 }};
global.requestAnimationFrame = () => {{}};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{ addEventListener() {{}} }};
const clip = {{
  id: 'r1', kind: 'midi', start: 4, len: 8,
  notes: [
    {{ noteId: 'a', t: 2, len: 2, pitch: 60, vel: 80, channel: 1 }},
  ],
}};
const commits = [], toasts = [];
global.HX = {{
  S: {{
    session: {{ tempo: 120, sig: [4, 4], loop: {{ on: true, start: 6, end: 10 }} }},
    ui: {{ clipId: 'r1', trackId: 't1', zoom: 16 }},
  }},
  on() {{}}, emit() {{}}, onFrame() {{}}, toast(m) {{ toasts.push(m); }}, css: () => '#888',
  findClip: () => ({{ track: {{ id: 't1' }}, clip }}),
  commit(label, ops) {{ commits.push({{ label, param: ops[0].param, added: ops[0].after.added || [] }}); return Promise.resolve(); }},
}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_tools.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/pianoroll.js'))}, 'utf8'));
const MT = HX.midiTools, PR = HX.pianoRoll;

/* 1. Seed dedup with constant RNG () => 0 */
const seedConst = MT.generateSeed({{ count: 10, root: 0, scaleId: 'major', minPitch: 60, maxPitch: 64, lengthBeats: 1, stepLen: 0.25, rng: () => 0 }});
const keys = seedConst.notes.map((n) => n.t + ':' + n.pitch);

/* 2. Loop range (clip starts at 4, loop 6..10 -> region-relative start=2, len=4) */
PR.state.selected = new Set();
PR.applyMidiTool('generateRhythm', {{ steps: 4, pulses: 2, pitch: 36 }});
const rhyLoop = commits[commits.length - 1].added.map((n) => ({{ t: n.t, len: n.len }}));

/* 3. Selection range overrides loop (note 'a' at t=2..4) */
PR.state.selected = new Set(['a']);
PR.applyMidiTool('generateSeed', {{ count: 2, root: 0, scaleId: 'major', minPitch: 60, maxPitch: 64, rng: () => 0 }});
const seedSel = commits[commits.length - 1].added.map((n) => n.t);

/* 4. Replace selection refuses cleanly */
const repRef = PR.applyMidiTool('generateRhythm', {{ steps: 4, pulses: 2, pitch: 36, replace: true }});

/* 5. Fold scroll clamp */
PR.state.scaleRoot = 0;
PR.state.scaleId = 'major';
PR.state.foldToScale = false;
const maxUnfolded = PR.maxScrollY();
PR.state.foldToScale = true;
const maxFolded = PR.maxScrollY();
PR.state.scrollY = 99999;
PR.clampScrollY();
const clampedY = PR.state.scrollY;

/* 6. Folding keeps the middle pitch in the middle of the view (notes stay on screen) */
PR.state.foldToScale = false;
PR.state.scrollY = (127 - 67) * 12 + 6 - 70;   /* E4 (64) .. G4 (67) area centred in a 140 px view */
const midBefore = 127 - Math.floor((PR.state.scrollY + 70) / 12);
PR.relayoutRows(() => {{ PR.state.foldToScale = true; }});
const vpF = PR.visiblePitches();
const midAfter = vpF[vpF.length - 1 - Math.floor((PR.state.scrollY + 70) / 12)];
PR.relayoutRows(() => {{ PR.state.foldToScale = false; }});
const midBack = 127 - Math.floor((PR.state.scrollY + 70) / 12);

console.log(JSON.stringify({{
  seedCount: seedConst.notes.length,
  seedUnique: new Set(keys).size,
  rhyLoop,
  seedSelInRange: seedSel.every((t) => t >= 2 && t < 4),
  repRefused: !!(repRef && repRef.refused),
  maxUnfolded,
  maxFolded,
  clampedY,
  midBefore, midAfter, midBack,
}}));
""")
        self.assertEqual(out["seedCount"], 10)
        self.assertEqual(out["seedUnique"], 10)
        self.assertEqual(out["rhyLoop"], [{"t": 2, "len": 1}, {"t": 4, "len": 1}])
        self.assertTrue(out["seedSelInRange"])
        self.assertFalse(out["repRefused"])
        self.assertLess(out["maxFolded"], out["maxUnfolded"])
        self.assertEqual(out["clampedY"], out["maxFolded"])
        self.assertEqual(out["midBefore"], 67)
        self.assertEqual(out["midAfter"], 67)
        self.assertEqual(out["midBack"], 67)

    def test_tools_against_mock_midi_engine(self):
        out = _run_node(f"""
const fs = require('fs');
const path = require('path');
global.window = global;
global.performance = {{ now: () => 0 }};
global.requestAnimationFrame = () => {{}};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{ addEventListener() {{}} }};

let mockEngine = null;
global.HX = {{
  S: {{ session: {{ tempo: 120, sig: [4, 4], sr: 48000, tracks: [] }}, ui: {{ clipId: 'r1', trackId: 't1', zoom: 16 }} }},
  on() {{}}, emit() {{}}, onFrame() {{}}, toast() {{}}, css: () => '#888', log() {{}}, hash: () => 1,
  opHandlers: {{}},
  arrange: {{ dirty: false }},
  mcp: {{
    connected: true,
    has: () => true,
    tools: {{ includes: () => true }},
    async call(tool, args) {{ return mockEngine.call(tool, args); }},
  }},
  findClip(id) {{
    for (const t of HX.S.session.tracks) {{
      const c = t.clips.find((x) => x.id === id);
      if (c) return {{ track: t, clip: c }};
    }}
    return null;
  }},
  async commit(label, ops) {{
    for (const op of ops) {{
      const h = HX.opHandlers[op.param];
      h.apply(op, op.after);
      await HX.sendRegionOp(op, op.after);
    }}
  }},
}};

const rootDir = {json.dumps(str(ROOT / 'js'))};
eval(fs.readFileSync(path.join(rootDir, 'mock.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'regions.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'midi_tools.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'pianoroll.js'), 'utf8'));

mockEngine = HX.createMockMidiEngine({{
  r1: [
    {{ noteId: 'n1', note: 60, velocity: 80, channel: 1, startRegionBeats: 0, lengthBeats: 2 }},
    {{ noteId: 'n2', note: 64, velocity: 80, channel: 1, startRegionBeats: 0, lengthBeats: 2 }},
  ],
}});
const track = {{ id: 't1', name: 'Keys', kind: 'midi', color: '#8eaab8', real: true, clips: [] }};
const clip = HX.regionToClip({{ regionId: 'r1', name: 'Lead', type: 'midi', startSample: 0, lengthSamples: 48000 * 4 }}, 48000, 120, 'Demo');
track.clips.push(clip);
HX.S.session.tracks.push(track);

(async () => {{
  await HX.loadClipNotes(clip);
  const PR = HX.pianoRoll;
  PR.state.scaleRoot = 0;
  PR.state.scaleId = 'major';

  /* Strum */
  mockEngine.calls.length = 0;
  await PR.applyMidiTool('strum', {{ direction: 'up', ms: 50 }});
  const strumWriteCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list').map((c) => c.tool);
  const afterStrumT = clip.notes.map((n) => Number(n.t.toFixed(3))).sort((a, b) => a - b);

  /* Humanize */
  mockEngine.calls.length = 0;
  await PR.applyMidiTool('humanizeTiming', {{ ms: 5, rng: () => 1.0 }});
  const humanWriteCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list').map((c) => c.tool);
  const afterHumanT = clip.notes.map((n) => Number(n.t.toFixed(3))).sort((a, b) => a - b);

  /* Generate Rhythm (adds 2 notes, no doubling of existing 2 notes -> total 4) */
  mockEngine.calls.length = 0;
  await PR.applyMidiTool('generateRhythm', {{ steps: 4, pulses: 2, pitch: 36 }});
  const rhyWriteCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list').map((c) => c.tool);
  const countAfterRhy = clip.notes.length;

  /* Generate Seed (adds 3 notes -> total 7, no doubling) */
  mockEngine.calls.length = 0;
  await PR.applyMidiTool('generateSeed', {{ count: 3, minPitch: 60, maxPitch: 72, rng: () => 0.25 }});
  const seedWriteCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list').map((c) => c.tool);
  const countAfterSeed = clip.notes.length;

  console.log(JSON.stringify({{
    strumWriteCalls, afterStrumT,
    humanWriteCalls, afterHumanT,
    rhyWriteCalls, countAfterRhy,
    seedWriteCalls, countAfterSeed,
  }}));
}})();
""")
        self.assertEqual(out["strumWriteCalls"], ["midi_note_edit"])
        self.assertEqual(out["afterStrumT"], [0.0, 0.1])
        self.assertEqual(out["humanWriteCalls"], ["midi_note_edit"])
        self.assertEqual(out["afterHumanT"], [0.01, 0.11])
        self.assertEqual(out["rhyWriteCalls"], ["midi_note_import_json_into_region"])
        self.assertEqual(out["countAfterRhy"], 4)
        self.assertEqual(out["seedWriteCalls"], ["midi_note_import_json_into_region"])
        self.assertEqual(out["countAfterSeed"], 7)

    def test_ui_hides_unavailable_replace_controls_and_strum_no_chords_feedback(self):
        out = _run_node(f"""
const fs = require('fs');
const toasts = [];
global.window = global;
global.performance = {{ now: () => 0 }};
global.requestAnimationFrame = () => {{}};
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{ addEventListener() {{}} }};
function mkEl(tag, attrs, ...children) {{
  const parts = tag.split('.');
  const el = {{
    tagName: parts[0].toUpperCase(),
    className: parts.slice(1).join(' '),
    style: {{}},
    attrs: Object.assign({{}}, attrs || {{}}),
    children: [],
    hidden: false,
    value: '',
    listeners: {{}},
    addEventListener(ev, fn) {{ (this.listeners[ev] = this.listeners[ev] || []).push(fn); }},
    append(...xs) {{ xs.forEach((x) => this.children.push(x)); }},
    setAttribute(k, v) {{ this.attrs[k] = v; }},
    get textContent() {{
      return this.children.map((c) => typeof c === 'string' ? c : c.textContent).join('');
    }},
    set textContent(v) {{ this.children = v === '' ? [] : [String(v)]; }},
    set innerHTML(v) {{ if (v === '') this.children = []; }},
  }};
  if (attrs && attrs.onchange) el.onchange = attrs.onchange;
  if (attrs && attrs.onclick) el.onclick = attrs.onclick;
  if (attrs && attrs.hidden) el.hidden = true;
  if (attrs && attrs.value != null) el.value = String(attrs.value);
  children.forEach((c) => el.children.push(c));
  return el;
}}
const clip = {{
  id: 'r1', kind: 'midi', start: 0, len: 4,
  notes: [
    {{ noteId: 'a', t: 0, len: 1, pitch: 60, vel: 80, channel: 1 }},
    {{ noteId: 'b', t: 1, len: 1, pitch: 64, vel: 80, channel: 1 }},
  ],
}};
global.HX = {{
  S: {{ session: {{ tempo: 120, sig: [4, 4] }}, ui: {{ clipId: 'r1', trackId: 't1', zoom: 16 }} }},
  h: mkEl,
  on() {{}}, emit() {{}}, onFrame() {{}}, toast(m) {{ toasts.push(m); }}, css: () => '#888',
  mcp: {{ has: () => true }},
  findClip: () => ({{ track: {{ id: 't1' }}, clip }}),
  commit() {{ return Promise.resolve(); }},
}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_tools.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/pianoroll.js'))}, 'utf8'));
const container = mkEl('div');
HX.pianoRoll.mount(container, {{ id: 't1', color: '#888' }}, clip);
function findByClass(node, cls) {{
  if (!node || typeof node !== 'object') return null;
  if (node.className && String(node.className).split(/\\s+/).includes(cls)) return node;
  for (const ch of (node.children || [])) {{
    const hit = findByClass(ch, cls);
    if (hit) return hit;
  }}
  return null;
}}
const root = container.children[0];
const toolPanel = findByClass(root, 'pr-tool-panel');
const toolsSel = findByClass(root, 'pr-tools-sel');
const toolValues = toolsSel.children.map((o) => o.value).filter(Boolean);

toolsSel.onchange({{ target: {{ value: 'generateRhythm' }} }});
const rhyText = toolPanel.textContent;
const rhyHasCheckbox = toolPanel.children.some((c) => c.children && c.children.some((x) => x.attrs && x.attrs.type === 'checkbox'));

toolsSel.onchange({{ target: {{ value: 'generateSeed' }} }});
const seedText = toolPanel.textContent;
const seedHasCheckbox = toolPanel.children.some((c) => c.children && c.children.some((x) => x.attrs && x.attrs.type === 'checkbox'));

const strumRes = HX.pianoRoll.applyMidiTool('strum', {{ direction: 'up', ms: 25 }});
clip.notes[1].t = 0;
const strumZero = HX.pianoRoll.applyMidiTool('strum', {{ direction: 'up', ms: 0 }});
console.log(JSON.stringify({{
  toolValues, rhyHasCheckbox, seedHasCheckbox, rhyText, seedText, strumRes, strumZero, toasts,
}}));
""")
        self.assertIn("chop", out["toolValues"])
        self.assertIn("arpeggiate", out["toolValues"])
        self.assertIn("strum", out["toolValues"])
        self.assertIn("generateRhythm", out["toolValues"])
        self.assertIn("generateSeed", out["toolValues"])
        self.assertFalse(out["rhyHasCheckbox"])
        self.assertFalse(out["seedHasCheckbox"])
        self.assertNotIn("Replace sel", out["rhyText"])
        self.assertNotIn("Replace sel", out["seedText"])
        self.assertIn("Notes (0 = use density)", out["seedText"])
        self.assertIn("Density %", out["seedText"])
        self.assertTrue(out["strumRes"]["noop"])
        self.assertEqual(len(out["toasts"]), 2)
        self.assertIn("No chords to strum", out["toasts"][0])
        self.assertTrue(out["strumZero"]["noop"])
        self.assertIn("0 ms", out["toasts"][1])


if __name__ == "__main__":
    unittest.main()
