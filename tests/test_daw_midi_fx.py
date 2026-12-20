"""Tests for Ableton Live 12 MIDI Effects Rack (HX.midiFx) in HypnoMix Studio.

Runs hypnomix/app/daw/js/midi_fx.js in Node to verify:
- All 6 built-in MIDI effects: Arpeggiator, Chord, Scale, Velocity, Note Length, Pitch
- Pure left-to-right chain processing, bypass handling, and immutability
- Track rack helpers (add, toggle, setParam, remove)
- Print to Clip committing transformed notes in one reversible undo step via HX.commit
- index.html and devices.js integration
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
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/midi_fx.js'))}, 'utf8'));
const MFX = global.HX.midiFx;
"""


class TestDawMidiFx(unittest.TestCase):
    def test_catalog_has_six_effects(self):
        out = _run_node(BASE_JS + """
console.log(JSON.stringify({
  types: MFX.CATALOG.map((c) => c.type),
  names: MFX.CATALOG.map((c) => c.name),
}));
""")
        self.assertEqual(
            out["types"],
            ["arpeggiator", "chord", "scale", "velocity", "note_length", "pitch", "humanize"],
        )
        self.assertEqual(
            out["names"],
            ["Arpeggiator", "Chord", "Scale", "Velocity", "Note Length", "Pitch", "Humanize"],
        )

    def test_arpeggiator_styles_and_octaves(self):
        out = _run_node(BASE_JS + """
const chord = [
  { noteId: 'n1', t: 0, len: 2, pitch: 60, vel: 90, channel: 1 },
  { noteId: 'n2', t: 0, len: 2, pitch: 64, vel: 90, channel: 1 },
  { noteId: 'n3', t: 0, len: 2, pitch: 67, vel: 90, channel: 1 },
];
const up = MFX.applyArpeggiator(chord, { style: 'up', rate: 0.5, gate: 0.8, octaves: 1 });
const down = MFX.applyArpeggiator(chord, { style: 'down', rate: 0.5, gate: 0.5, octaves: 1 });
const updown = MFX.applyArpeggiator(chord, { style: 'updown', rate: 0.5, gate: 0.8, octaves: 1 });
const oct2 = MFX.applyArpeggiator([chord[0]], { style: 'up', rate: 0.5, gate: 0.8, octaves: 2 });
const rand = MFX.applyArpeggiator(chord, { style: 'random', rate: 0.5, gate: 0.8, octaves: 1 }, { rng: () => 0.99 });
console.log(JSON.stringify({
  upPitches: up.map((n) => n.pitch),
  upLens: up.map((n) => n.len),
  downPitches: down.map((n) => n.pitch),
  downLens: down.map((n) => n.len),
  updownPitches: updown.map((n) => n.pitch),
  oct2Pitches: oct2.map((n) => n.pitch),
  randPitches: rand.map((n) => n.pitch),
}));
""")
        self.assertEqual(out["upPitches"], [60, 64, 67, 60])
        self.assertEqual(out["upLens"], [0.4, 0.4, 0.4, 0.4])
        self.assertEqual(out["downPitches"], [67, 64, 60, 67])
        self.assertEqual(out["downLens"], [0.25, 0.25, 0.25, 0.25])
        self.assertEqual(out["updownPitches"], [60, 64, 67, 64])
        self.assertEqual(out["oct2Pitches"], [60, 72, 60, 72])
        self.assertEqual(out["randPitches"], [67, 67, 67, 67])

    def test_chord_scale_velocity_note_length_pitch(self):
        out = _run_node(BASE_JS + """
const single = [{ noteId: 'n1', t: 0, len: 1.0, pitch: 60, vel: 64, channel: 1 }];
const chorded = MFX.applyChord(single, { shift1: 4, shift2: 7, shift3: 11, shift4: 0 });
const scaled = MFX.applyScale([{ noteId: 's1', t: 0, len: 1, pitch: 61, vel: 80, channel: 1 }], { root: 0, mode: 'major' });
const velRange = MFX.applyVelocity(
  [
    { noteId: 'v1', t: 0, len: 1, pitch: 60, vel: 1, channel: 1 },
    { noteId: 'v2', t: 1, len: 1, pitch: 60, vel: 127, channel: 1 },
  ],
  { outLow: 40, outHigh: 100, drive: 0, random: 0 }
);
const velRand = MFX.applyVelocity(single, { outLow: 1, outHigh: 127, drive: 0, random: 10 }, { rng: () => 1.0 });
const lenGate = MFX.applyNoteLength(single, { mode: 'gate', gate: 50, beats: 0.25 });
const lenFixed = MFX.applyNoteLength(single, { mode: 'fixed', gate: 50, beats: 0.25 });
const pitched = MFX.applyPitch(single, { semitones: -12 });
const clamped = MFX.applyPitch([{ noteId: 'c1', t: 0, len: 1, pitch: 120, vel: 80, channel: 1 }], { semitones: 24 });
console.log(JSON.stringify({
  chordPitches: chorded.map((n) => n.pitch),
  scaledPitch: scaled[0].pitch,
  velRange: velRange.map((n) => n.vel),
  velRand: velRand[0].vel,
  lenGate: lenGate[0].len,
  lenFixed: lenFixed[0].len,
  pitched: pitched[0].pitch,
  clamped: clamped[0].pitch,
}));
""")
        self.assertEqual(out["chordPitches"], [60, 64, 67, 71])
        self.assertEqual(out["scaledPitch"], 60)
        self.assertEqual(out["velRange"], [40, 100])
        self.assertEqual(out["velRand"], 74)
        self.assertAlmostEqual(out["lenGate"], 0.5)
        self.assertAlmostEqual(out["lenFixed"], 0.25)
        self.assertEqual(out["pitched"], 48)
        self.assertEqual(out["clamped"], 127)

    def test_chain_order_bypass_and_print_to_clip_undo(self):
        out = _run_node(BASE_JS + """
const clip = {
  id: 'clip1',
  name: 'Keys 1',
  kind: 'midi',
  notes: [{ noteId: 'orig1', t: 0, len: 1.0, pitch: 60, vel: 80, channel: 1 }],
};
const track = { id: 't1', name: 'Keys', kind: 'midi', clips: [clip], midiFx: [] };
global.HX.findClip = (id) => (id === clip.id ? { track, clip } : null);

const committed = [];
global.HX.commit = (label, ops) => {
  committed.push({ label, ops });
  ops.forEach((op) => global.HX.opHandlers[op.param].apply(op, op.after));
};

const fxChord = MFX.addEffect(track, 'chord', { shift1: 4, shift2: 7, shift3: 0, shift4: 0 });
const fxPitch = MFX.addEffect(track, 'pitch', { semitones: 12 });
const fxBypassed = MFX.addEffect(track, 'note_length', { mode: 'fixed', beats: 0.125 });
MFX.toggleEffect(track, fxBypassed.id, false);

const res = MFX.printToClip(track, clip);
const afterPitches = clip.notes.map((n) => n.pitch);
const afterLen = clip.notes[0].len;

// Simulate Undo via opHandler
const op = committed[0].ops[0];
global.HX.opHandlers[op.param].apply(op, op.before);
const undonePitches = clip.notes.map((n) => n.pitch);

// Simulate Redo via opHandler
global.HX.opHandlers[op.param].apply(op, op.after);
const redonePitches = clip.notes.map((n) => n.pitch);

MFX.removeEffect(track, fxChord.id);
console.log(JSON.stringify({
  commitCount: committed.length,
  opParam: op.param,
  beforeCount: res.beforeCount,
  afterCount: res.afterCount,
  afterPitches,
  afterLen,
  undonePitches,
  redonePitches,
  remainingFx: track.midiFx.length,
}));
""")
        self.assertEqual(out["commitCount"], 1)
        self.assertEqual(out["opParam"], "midiFxPrint")
        self.assertEqual(out["beforeCount"], 1)
        self.assertEqual(out["afterCount"], 3)
        self.assertEqual(out["afterPitches"], [72, 76, 79])
        self.assertAlmostEqual(out["afterLen"], 1.0)
        self.assertEqual(out["undonePitches"], [60])
        self.assertEqual(out["redonePitches"], [72, 76, 79])
        self.assertEqual(out["remainingFx"], 2)

    def test_print_to_clip_writes_the_engine_region(self):
        # QA v1.0.3: the print had no engine call, so the region re-read put the old notes back
        out = _run_node(BASE_JS + """
(async () => {
  const clip = { id: '86746', name: 'Keys 1', kind: 'midi', real: true,
    notes: [{ noteId: 17839, t: 0, len: 1, pitch: 60, vel: 80, channel: 1 }, { noteId: 17840, t: 1, len: 1, pitch: 62, vel: 90, channel: 1 }] };
  const track = { id: 't1', name: 'Keys', kind: 'midi', real: true, clips: [clip], midiFx: [] };
  global.HX.findClip = (id) => (id === clip.id ? { track, clip } : null);
  const calls = [];
  let loaded = 0;
  global.HX.loadClipNotes = async () => { loaded++; };
  global.HX.mcp = { connected: true, call: async (tool, args) => {
    calls.push({ tool, args });
    return { summary: {} };
  } };
  const ops = [];
  global.HX.commit = (label, list) => { list.forEach((op) => { ops.push(op); global.HX.opHandlers[op.param].apply(op, op.after); }); };
  MFX.addEffect(track, 'pitch', { semitones: 7 });
  MFX.printToClip(track, clip);
  const op = ops[0];
  const h = global.HX.opHandlers.midiFxPrint;
  await h.send(op, op.after);
  // an empty clip (or one whose notes are not read yet) prints nothing: the engine's notes are never wiped
  const empty = { id: '86747', name: 'Empty', kind: 'midi', real: true, notes: [] };
  track.clips.push(empty);
  const before = calls.length;
  const emptyRes = MFX.printToClip(track, empty);
  console.log(JSON.stringify({ undo: h.undo, calls, loaded, desc: h.call(op, op.after).tool, emptyRes, emptyCalls: calls.length - before, emptyOps: ops.length }));
})();
""")
        self.assertEqual(out["undo"], "edit midi notes")   # one midi_note_edit = one engine undo step of that name
        self.assertEqual(out["desc"], "midi_note_edit")
        edit = [c for c in out["calls"] if c["tool"] == "midi_note_edit"]
        self.assertEqual(len(edit), 1)
        self.assertEqual(edit[0]["args"]["regionId"], "86746")
        edits = edit[0]["args"]["edits"]
        self.assertEqual(sorted(e["noteId"] for e in edits if e.get("delete")), [17839, 17840])
        self.assertEqual([e["note"] for e in edits if e.get("add")], [67, 69])
        self.assertEqual(out["loaded"], 1)
        self.assertIsNone(out["emptyRes"])
        self.assertEqual(out["emptyCalls"], 0)
        self.assertEqual(out["emptyOps"], 1)

    def test_index_and_devices_integration(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        devices_js = (ROOT / "js/devices.js").read_text(encoding="utf-8")
        self.assertIn('<script src="js/midi_fx.js"></script>', html)
        self.assertIn("renderMidiFxRack", devices_js)
        self.assertIn("+ MIDI FX", devices_js)
        self.assertIn("Print to Clip", devices_js)


if __name__ == "__main__":
    unittest.main()
