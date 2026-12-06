"""The piano roll's expression lanes write the engine's MIDI controllers (midi_cc_write, one undo step), are read back
with the notes (midi_cc_list), and a whole-clip Dup makes the MIDI region longer (region_resize_samples) before it adds
the copied notes. Runs the real page scripts in Node against the mock MIDI engine (tests/test_daw_pianoroll.py's harness).
"""
import json
import unittest

from tests.test_daw_pianoroll import HARNESS, ROOT, _run_node

EXTRA = """
eval(fs.readFileSync(path.join(rootDir, 'pr_mpe_multi.js'), 'utf8'));
HX.mcp.tools.push('midi_cc_write', 'midi_cc_list', 'region_resize_samples');
const ccStore = [];      /* what midi_cc_write left: {channel, kind, controller, points} */
const engineCalls = [];
const baseCall = HX.mcp.call;
HX.mcp.call = async (tool, args) => {
  engineCalls.push({ tool, args: JSON.parse(JSON.stringify(args || {})) });
  if (tool === 'midi_cc_write') {
    const key = (l) => l.channel + '/' + l.kind + '/' + (l.controller == null ? '' : l.controller);
    let l = ccStore.find((x) => key(x) === key(args));
    if (!l) { l = { channel: args.channel, kind: args.kind, controller: args.controller, points: [] }; ccStore.push(l); }
    l.points = l.points.filter((p) => p.beat < args.start_beats - 1e-9 || p.beat > args.end_beats + 1e-9).concat(args.points);
    return { regionId: args.region_id, written: args.points.length };
  }
  if (tool === 'midi_cc_list') return { regionId: args.region_id, count: ccStore.length, lists: JSON.parse(JSON.stringify(ccStore)) };
  if (tool === 'region_resize_samples') return { regionId: args.regionId, endSample: args.endSample };
  return baseCall(tool, args);
};
"""


class MidiExpressionTests(unittest.TestCase):
    def test_lane_points_convert_both_ways(self):
        r = _run_node(HARNESS + EXTRA + """
const M = HX.prMpeMulti;
const note = { noteId: 'x', t: 2, len: 2, channel: 5 };
const out = {
  bend: M.laneWriteArgs('r9', note, 'bend', [{ t: 0, v: 0 }, { t: 0.5, v: 12 }, { t: 1, v: -48 }], 48),
  bend2: M.laneWriteArgs('r9', note, 'bend', [{ t: 0.5, v: 2 }], 2),
  slide: M.laneWriteArgs('r9', note, 'slide', [{ t: 0.25, v: 100 }], 48),
  pressure: M.laneWriteArgs('r9', note, 'pressure', [{ t: 1, v: 300 }], 48),
  velocity: M.laneWriteArgs('r9', note, 'velocity', [], 48),
  back: M.fromEngineValue('bend', 2048, 48),
};
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["bend"]["kind"], "bend")
        self.assertEqual(r["bend"]["channel"], 5)
        self.assertEqual(r["bend"]["mode"], "replace-range")
        self.assertEqual((r["bend"]["start_beats"], r["bend"]["end_beats"]), (2, 4))
        self.assertEqual(r["bend"]["points"], [{"beat": 2, "value": 0}, {"beat": 3, "value": 2048}, {"beat": 4, "value": -8192}])
        self.assertEqual(r["bend2"]["points"], [{"beat": 3, "value": 8191}])     # a 2-semitone range: +2 is the top
        self.assertEqual(r["slide"]["kind"], "cc")
        self.assertEqual(r["slide"]["controller"], 74)
        self.assertEqual(r["slide"]["points"], [{"beat": 2.5, "value": 100}])
        self.assertEqual(r["pressure"]["points"], [{"beat": 4, "value": 127}])
        self.assertIsNone(r["velocity"])
        self.assertEqual(r["back"], 12)

    def test_lane_edit_writes_the_engine_reads_back_and_undoes(self):
        r = _run_node(HARNESS + EXTRA + """
(async () => {
  const out = {};
  await HX.loadClipNotes(clip);
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  HX.S.history.length = 0;
  const n1 = clip.notes.find((n) => n.noteId === 'n1');
  n1.mpe = { bend: [{ t: 0.5, v: 12 }], slide: [], pressure: [] };
  let committed = null;
  const realCommit = HX.commit;
  HX.commit = async (label, ops) => { committed = { label, ops }; return realCommit(label, ops); };
  await HX.pianoRoll.commitLaneEdit(n1, 'bend', []);
  out.label = committed.label;
  out.param = committed.ops[0].param;
  out.undoName = HX.opHandlers.midiExpr.undo;
  out.beforeBend = committed.ops[0].before.notes.find((n) => n.noteId === 'n1').mpe.bend;
  out.write = engineCalls.filter((c) => c.tool === 'midi_cc_write');
  const bendOp = committed.ops[0];

  /* the write read the notes back (with their lanes): the clip holds new note objects now */
  const n1b = clip.notes.find((n) => n.noteId === 'n1');
  out.bendAfterWrite = n1b.mpe && n1b.mpe.bend;
  n1b.mpe.slide = [{ t: 0, v: 90 }];
  await HX.pianoRoll.commitLaneEdit(n1b, 'slide', []);
  out.slideWrite = engineCalls.filter((c) => c.tool === 'midi_cc_write').slice(-1)[0].args;

  /* a fresh read (a reload of the page): the lanes come back from the engine's controllers */
  clip.notes.forEach((n) => { delete n.mpe; });
  clip.notesAt = 0;
  await HX.loadClipNotes(clip);
  const r1 = clip.notes.find((n) => n.noteId === 'n1'), r2 = clip.notes.find((n) => n.noteId === 'n2');
  out.readBend = r1.mpe && r1.mpe.bend;
  out.readSlide = r1.mpe && r1.mpe.slide;
  out.otherNote = r2.mpe || null;           /* another channel: none of n1's lane */

  /* the view's undo puts the lane it had back */
  HX.opHandlers.midiExpr.apply(bendOp, bendOp.before);
  out.afterUndo = clip.notes.find((n) => n.noteId === 'n1').mpe.bend;

  /* velocity lane: the note's own, no controller write */
  const before = engineCalls.length;
  HX.pianoRoll.commitLaneEdit(clip.notes[0], 'velocity', []);
  out.velocityCalls = engineCalls.length - before;
  console.log(JSON.stringify(out));
})();
""")
        self.assertEqual(r["param"], "midiExpr")
        self.assertEqual(r["undoName"], "edit midi controller")
        self.assertEqual(r["label"], "Edit pitch bend")
        self.assertEqual(r["beforeBend"], [])
        self.assertEqual(len(r["write"]), 1)
        a = r["write"][0]["args"]
        self.assertEqual(a["region_id"], "r1")
        self.assertEqual(a["channel"], 3)
        self.assertEqual(a["kind"], "bend")
        self.assertEqual(a["points"], [{"beat": 0.63, "value": 2048}])
        self.assertAlmostEqual(a["start_beats"], 0.13)
        self.assertAlmostEqual(a["end_beats"], 1.13)
        self.assertEqual(r["bendAfterWrite"], [{"t": 0.5, "v": 12}])
        self.assertEqual(r["slideWrite"]["controller"], 74)
        self.assertEqual(r["slideWrite"]["points"][0]["value"], 90)
        self.assertEqual(r["readBend"], [{"t": 0.5, "v": 12}])
        self.assertEqual(r["readSlide"], [{"t": 0, "v": 90}])
        self.assertIsNone(r["otherNote"])
        self.assertEqual(r["afterUndo"], [])
        self.assertEqual(r["velocityCalls"], 0)

    def test_whole_clip_dup_extends_the_region_first(self):
        r = _run_node(HARNESS + EXTRA + """
(async () => {
  const out = {};
  await HX.loadClipNotes(clip);
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  out.lenBefore = clip.len;
  HX.pianoRoll.state.selected = new Set();
  engineCalls.length = 0;
  let ops = null;
  const realCommit = HX.commit;
  HX.commit = async (label, o) => { ops = o.map((x) => x.param); out.label = label; return realCommit(label, o); };
  await HX.pianoRoll.duplicateLoopOrSelected();
  out.ops = ops;
  out.tools = engineCalls.map((c) => c.tool).filter((t) => t !== 'midi_note_list' && t !== 'midi_cc_list');
  out.resize = engineCalls.find((c) => c.tool === 'region_resize_samples');
  out.lenAfter = clip.len;
  out.count = clip.notes.length;
  out.copies = clip.notes.filter((n) => n.t >= out.lenBefore).map((n) => [n.t, n.channel]);
  console.log(JSON.stringify(out));
})();
""")
        self.assertEqual(r["label"], "Duplicate clip")
        self.assertEqual(r["ops"], ["regionTrim", "midiNotesImport"])
        self.assertEqual(r["tools"][:2], ["region_resize_samples", "midi_note_import_json_into_region"])
        self.assertEqual(r["resize"]["args"]["startSample"], 0)
        self.assertEqual(r["resize"]["args"]["endSample"], 48000 * 16)
        self.assertAlmostEqual(r["lenAfter"], 2 * r["lenBefore"])
        self.assertEqual(r["count"], 4)
        self.assertEqual(sorted(c[1] for c in r["copies"]), [3, 4])

    def test_dup_copies_lanes_in_one_commit(self):
        r = _run_node(HARNESS + EXTRA + """
(async () => {
  const out = {};
  await HX.loadClipNotes(clip);
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  const n1 = clip.notes.find((n) => n.noteId === 'n1');
  n1.mpe = { bend: [{ t: 0.5, v: 12 }], slide: [{ t: 0, v: 90 }], pressure: [] };
  const realCommit = HX.commit;
  const commits = [];
  HX.commit = async (label, o) => { commits.push({ label, params: o.map((x) => x.param), ops: o }); return realCommit(label, o); };
  /* whole clip */
  HX.pianoRoll.state.selected = new Set();
  const lenBefore = clip.len, n1t = n1.t, n1ch = n1.channel, n1len = n1.len;
  engineCalls.length = 0;
  await HX.pianoRoll.duplicateLoopOrSelected();
  out.whole = { params: commits[0].params, commits: commits.length,
    writes: engineCalls.filter((c) => c.tool === 'midi_cc_write').map((c) => c.args),
    lenBefore, n1t, n1ch, n1len };
  out.wholeCopy = clip.notes.filter((n) => n.t >= lenBefore && n.mpe).map((n) => n.mpe);
  /* selected */
  commits.length = 0;
  const src = clip.notes.filter((n) => n.t < lenBefore).sort((a, b) => a.t - b.t)[0];
  const srcId = src.noteId;
  src.mpe = { bend: [{ t: 1, v: -6 }], slide: [], pressure: [{ t: 0, v: 50 }] };
  HX.pianoRoll.state.selected = new Set([srcId]);
  engineCalls.length = 0;
  await HX.pianoRoll.duplicateLoopOrSelected();
  out.sel = { label: commits[0].label, params: commits[0].params, commits: commits.length,
    writes: engineCalls.filter((c) => c.tool === 'midi_cc_write').map((c) => c.args) };
  const entry = commits[0];
  out.selUndoNames = entry.ops.filter((o) => o.param === 'midiExpr').map((o) => HX.opHandlers.midiExpr.undo);
  /* one undo (view side) restores the original notes and lanes */
  entry.ops.slice().reverse().forEach((o) => HX.opHandlers[o.param].apply(o, o.before));
  const back = clip.notes.find((n) => n.noteId === srcId);
  out.undoCount = clip.notes.length;
  out.undoLane = back.mpe;
  console.log(JSON.stringify(out));
})();
""")
        w = r["whole"]
        self.assertEqual(w["params"], ["regionTrim", "midiNotesImport", "midiExpr", "midiExpr"])
        self.assertEqual(w["commits"], 1)
        self.assertEqual([x["kind"] for x in w["writes"]], ["bend", "cc"])
        for x in w["writes"]:
            self.assertEqual(x["channel"], w["n1ch"])
            self.assertAlmostEqual(x["start_beats"], w["n1t"] + w["lenBefore"])
            self.assertAlmostEqual(x["end_beats"], w["n1t"] + w["lenBefore"] + w["n1len"])
        self.assertEqual(w["writes"][0]["points"][0]["value"], 2048)
        self.assertEqual(r["wholeCopy"], [{"bend": [{"t": 0.5, "v": 12}], "slide": [{"t": 0, "v": 90}], "pressure": []}])
        s = r["sel"]
        self.assertEqual(s["label"], "Duplicate notes")
        self.assertEqual(s["params"], ["midiNotesImport", "midiExpr", "midiExpr"])
        self.assertEqual(s["commits"], 1)
        self.assertEqual([x["kind"] for x in s["writes"]], ["bend", "pressure"])
        self.assertEqual(r["selUndoNames"], ["edit midi controller"] * 2)
        self.assertEqual(r["undoCount"], 4)
        self.assertEqual(r["undoLane"]["bend"], [{"t": 1, "v": -6}])


if __name__ == "__main__":
    unittest.main()
