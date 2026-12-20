"""Tests for Piano Roll Groove Pool / Swing and MIDI Ops (r35-live-groove-swing-midi-ops).

Runs hypnomix/app/daw/js/midi_ops.js, mock.js, and pianoroll.js in Node to verify:
- Groove / Swing (0%-100% on 8th and 16th off-beats, Groove Pool presets)
- Legato (extends to next note start, avoids overlap)
- Invert (mirrors pitches around selection vertical center)
- Reverse (reverses note positions within selection span)
- x2 / /2 speed (doubles or halves note start offsets and lengths)
- Per-note Probability / Chance (0%-100%) metadata and visual indicator
- Single reversible undo step (one midi_note_edit batch per transform)
- index.html script load order (midi_ops.js before pianoroll.js)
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
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_ops.js'))}, 'utf8'));
const MO = global.HX.midiOps;
"""


class TestDawMidiOpsPro(unittest.TestCase):
    def test_script_load_order_in_index_html(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        ops_idx = html.find('src="js/midi_ops.js"')
        pr_idx = html.find('src="js/pianoroll.js"')
        self.assertGreater(ops_idx, 0, "midi_ops.js must be loaded in index.html")
        self.assertGreater(pr_idx, ops_idx, "midi_ops.js must be loaded before pianoroll.js")

    def test_swing_16th_and_8th_and_presets(self):
        out = _run_node(BASE_JS + """
const notes16 = [
  { noteId: 'n1', t: 0.0, len: 0.25, pitch: 36, vel: 100, channel: 1 },
  { noteId: 'n2', t: 0.25, len: 0.25, pitch: 42, vel: 90, channel: 1 },
  { noteId: 'n3', t: 0.5, len: 0.25, pitch: 38, vel: 100, channel: 1 },
  { noteId: 'n4', t: 0.75, len: 0.25, pitch: 42, vel: 90, channel: 1 },
];
const sw50 = MO.swing(notes16, { division: '1/16', amount: 50 });
const sw0 = MO.swing(notes16, { division: '1/16', amount: 0 });
const notes8 = [
  { noteId: 'a1', t: 0.0, len: 0.5, pitch: 60, vel: 100, channel: 1 },
  { noteId: 'a2', t: 0.5, len: 0.5, pitch: 62, vel: 100, channel: 1 },
  { noteId: 'a3', t: 1.0, len: 0.5, pitch: 64, vel: 100, channel: 1 },
];
const sw8 = MO.swing(notes8, { division: '1/8', amount: 100 });
const preset = MO.swing(notes16, { groove: 'triplet_16' });
console.log(JSON.stringify({
  sw50Times: sw50.notes.map((n) => n.t),
  sw50Edits: sw50.edits.length,
  sw0Edits: sw0.edits.length,
  sw8Times: sw8.notes.map((n) => n.t),
  presetEdits: preset.edits.length,
  grooves: Object.keys(MO.GROOVES),
}));
""")
        # 16th step = 0.25, 50% swing shifts off-beats by 0.25 * 0.5 * 0.5 = 0.0625
        self.assertEqual(out["sw50Times"], [0.0, 0.3125, 0.5, 0.8125])
        self.assertEqual(out["sw50Edits"], 2)
        self.assertEqual(out["sw0Edits"], 0)
        # 8th step = 0.5, 100% swing shifts off-beat at 0.5 by 0.25 -> 0.75
        self.assertEqual(out["sw8Times"], [0.0, 0.75, 1.0])
        self.assertEqual(out["presetEdits"], 2)
        self.assertIn("triplet_16", out["grooves"])

    def test_legato_extends_and_avoids_overlap(self):
        out = _run_node(BASE_JS + """
const notes = [
  { noteId: 'n1', t: 0.0, len: 0.25, pitch: 60, vel: 100, channel: 1 },
  { noteId: 'n2', t: 1.0, len: 1.5,  pitch: 64, vel: 100, channel: 1 },
  { noteId: 'n3', t: 2.0, len: 0.5,  pitch: 67, vel: 100, channel: 1 },
];
const res = MO.legato(notes);
console.log(JSON.stringify({
  lens: res.notes.map((n) => n.len),
  edits: res.edits,
  label: res.label,
}));
""")
        # n1 extended 0.25 -> 1.0, n2 trimmed 1.5 -> 1.0 (no overlap with n3), n3 unchanged 0.5
        self.assertEqual(out["lens"], [1.0, 1.0, 0.5])
        self.assertEqual(len(out["edits"]), 2)
        self.assertEqual(out["label"], "Legato notes")

    def test_invert_reverse_and_speed_scale(self):
        out = _run_node(BASE_JS + """
const notes = [
  { noteId: 'n1', t: 1.0, len: 0.5, pitch: 60, vel: 100, channel: 1 },
  { noteId: 'n2', t: 2.0, len: 1.0, pitch: 64, vel: 100, channel: 1 },
  { noteId: 'n3', t: 3.0, len: 0.5, pitch: 72, vel: 100, channel: 1 },
];
const inv = MO.invert(notes);
const rev = MO.reverse(notes);
const dbl = MO.doubleTime(notes);
const hlf = MO.halfTime(notes);
const prob = MO.setProbability(notes, { probability: 65 });
const probClamp = MO.setProbability(notes, { probability: 150 });
console.log(JSON.stringify({
  invPitches: inv.notes.map((n) => n.pitch),
  revTimes: rev.notes.map((n) => n.t),
  dblTimes: dbl.notes.map((n) => n.t),
  dblLens: dbl.notes.map((n) => n.len),
  hlfTimes: hlf.notes.map((n) => n.t),
  hlfLens: hlf.notes.map((n) => n.len),
  probVals: prob.notes.map((n) => n.probability),
  probEdits: prob.edits.length,
  probClampEdits: probClamp.edits.length,
}));
""")
        # Invert: min=60, max=72 -> 60->72, 64->68, 72->60
        self.assertEqual(out["invPitches"], [72, 68, 60])
        # Reverse: span [1.0, 3.5] -> n1[1,1.5]->3.0, n2[2,3]->1.5, n3[3,3.5]->1.0
        self.assertEqual(out["revTimes"], [3.0, 1.5, 1.0])
        # Double (x2) anchored at t=1.0: offsets 0,1,2 -> 0,2,4 => t=1,3,5; lens 1,2,1
        self.assertEqual(out["dblTimes"], [1.0, 3.0, 5.0])
        self.assertEqual(out["dblLens"], [1.0, 2.0, 1.0])
        # Halve (/2) anchored at t=1.0: offsets 0,1,2 -> 0,0.5,1 => t=1,1.5,2; lens 0.25,0.5,0.25
        self.assertEqual(out["hlfTimes"], [1.0, 1.5, 2.0])
        self.assertEqual(out["hlfLens"], [0.25, 0.5, 0.25])
        # Probability
        self.assertEqual(out["probVals"], [65, 65, 65])
        self.assertEqual(out["probEdits"], 3)
        self.assertEqual(out["probClampEdits"], 0)

    def test_pianoroll_single_undo_batch_and_mock_roundtrip(self):
        out = _run_node(f"""
const fs = require('fs');
global.window = global;
global.requestAnimationFrame = (fn) => 0;
global.getComputedStyle = () => ({{ getPropertyValue: () => '' }});
global.document = {{
  documentElement: {{}},
  addEventListener: () => {{}},
}};
function mkEl(tag, attrs, children) {{
  const el = {{
    tag, attrs: attrs || {{}}, children: children || [], style: {{}},
    hidden: false, value: '', textContent: '', innerHTML: '',
    addEventListener: () => {{}}, setAttribute: (k, v) => {{ el.attrs[k] = v; }},
    append: (...xs) => {{ el.children.push(...xs); }},
    getContext: () => ({{
      fillRect: () => {{}}, strokeRect: () => {{}}, fillText: () => {{}},
      setTransform: () => {{}}, clearRect: () => {{}},
    }}),
    clientWidth: 400, clientHeight: 200,
    contains: () => false, isConnected: true,
  }};
  return el;
}}
const clips = [{{
  id: 'c1', kind: 'midi', start: 0, len: 4, real: true,
  notes: [
    {{ noteId: 'n1', t: 0.0, len: 0.25, pitch: 60, vel: 100, channel: 1 }},
    {{ noteId: 'n2', t: 0.25, len: 0.25, pitch: 64, vel: 90, channel: 1 }},
    {{ noteId: 'n3', t: 0.5, len: 0.25, pitch: 67, vel: 95, channel: 1 }},
  ],
}}];
const track = {{ id: 't1', name: 'Synth', color: '#8eaab8', clips }};
const commits = [];
global.HX = {{
  S: {{ session: {{ tempo: 120, sig: [4, 4] }}, ui: {{ zoom: 16 }} }},
  h: (sel, attrs, ...children) => mkEl(sel, attrs, children),
  on: () => {{}},
  emit: () => {{}},
  findClip: (id) => (id === 'c1' ? {{ track, clip: clips[0] }} : null),
  commit: (label, ops) => {{
    commits.push({{ label, ops }});
    ops.forEach((op) => {{
      const hdl = global.HX.opHandlers[op.param];
      if (hdl && hdl.apply) hdl.apply(op, op.after);
      if (hdl && hdl.call) {{
        const c = hdl.call(op, op.after);
        if (c) mock.call(c.tool, c.args);
      }}
    }});
    return true;
  }},
  mcp: {{ connected: true, has: () => true, call: () => Promise.resolve(null) }},
}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/mock.js'))}, 'utf8'));
const mock = global.HX.createMockMidiEngine({{ c1: clips[0].notes }});
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_tools.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_ops.js'))}, 'utf8'));
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/pianoroll.js'))}, 'utf8'));

const container = mkEl('div');
global.HX.pianoRoll.mount(container, track, clips[0]);

global.HX.pianoRoll.applyMidiOp('swing', {{ division: '1/16', amount: 50 }});
const afterSwingT = clips[0].notes.map((n) => n.t);
global.HX.pianoRoll.applyMidiOp('setProbability', {{ probability: 75 }});
const afterProb = clips[0].notes.map((n) => n.probability);
const mockList = mock.call('midi_note_list', {{ regionId: 'c1' }});

// Verify undo restores prior notes
const lastOp = commits[commits.length - 1].ops[0];
global.HX.opHandlers[lastOp.param].apply(lastOp, lastOp.before);
const afterUndoProb = clips[0].notes.map((n) => n.probability);

console.log(JSON.stringify({{
  commitCount: commits.length,
  commitLabels: commits.map((c) => c.label),
  opCounts: commits.map((c) => c.ops.length),
  afterSwingT,
  afterProb,
  mockProbs: mockList.notes.map((n) => n.probability),
  afterUndoProb,
  mockEditCalls: mock.calls.filter((c) => c.tool === 'midi_note_edit').length,
}}));
""")
        self.assertEqual(out["commitCount"], 2)
        self.assertEqual(out["commitLabels"], ["Apply groove / swing", "Set note probability"])
        self.assertEqual(out["opCounts"], [1, 1])
        self.assertEqual(out["afterSwingT"], [0.0, 0.3125, 0.5])
        self.assertEqual(out["afterProb"], [75, 75, 75])
        self.assertEqual(out["mockProbs"], [75, 75, 75])
        self.assertEqual(out["afterUndoProb"], [None, None, None])
        self.assertEqual(out["mockEditCalls"], 2)


if __name__ == "__main__":
    unittest.main()
