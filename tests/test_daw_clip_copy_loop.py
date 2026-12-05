"""Clip Copy/Cut/Paste (⌘C / ⌘X / ⌘V) and Clip Looping in HypnoMix Studio."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

DAW = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"
ROOT = Path(__file__).resolve().parents[1]

STANDINS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var localStorage = { getItem: function () { return null; }, setItem: function () {} };
var performance = { now: function () { return 0; } };
var calls = [], commits = [], toasts = [], emitted = [], logs = [];

var tAudio1 = { id: 't1', name: 'Lead', role: 'vocal', kind: 'audio', real: true, clips: [
  { id: 'r1', name: 'Verse', kind: 'audio', real: true, source: 'verse.wav', start: 4, len: 8, gainDb: -1.5, fadeIn: 0, fadeOut: 0, peaks: new Float32Array([0.2, 0.5, 0.25]) }
] };
var tAudio2 = { id: 't2', name: 'Double', role: 'vocal', kind: 'audio', real: true, clips: [] };
var tMidi = { id: 't3', name: 'Keys', role: 'keys', kind: 'midi', real: false, clips: [
  { id: 'm1', name: 'Chords', kind: 'midi', real: false, start: 0, len: 4, gainDb: 0, fadeIn: 0, fadeOut: 0, notes: [{ pitch: 60, t: 0, len: 1, vel: 100 }] }
] };
var allT = [tAudio1, tAudio2, tMidi];

var HX = window.HX = {
  PEAK_RES: 48,
  S: {
    session: { name: 'Demo', tempo: 120, sampleRate: 48000, tracks: allT, returns: [], master: null },
    ui: { view: 'arrange', clipId: 'r1', trackId: 't1', bottom: 'clip', zoom: 8 },
    transport: { pos: 16 },
    clipboard: null,
    history: [],
    future: [],
    log: [],
  },
  arrange: { dirty: false },
  clamp: function (v, a, b) { return v < a ? a : v > b ? b : v; },
  hash: function () { return 1; },
  allTracks: function () { return allT; },
  track: function (id) { return allT.find(function (t) { return t.id === id; }); },
  findClip: function (id) {
    for (var i = 0; i < allT.length; i++) {
      var c = allT[i].clips.find(function (x) { return x.id === id; });
      if (c) return { track: allT[i], clip: c };
    }
    return null;
  },
  pos: function () { return HX.S.transport.pos; },
  bbtStr: function (b) { return 'bar ' + (Math.floor(b / 4) + 1); },
  editBlocked: function () { return ''; },
  toast: function (msg) { toasts.push(msg); },
  log: function (src, text) { logs.push({ src: src, text: text }); },
  emit: function (ev, data) { emitted.push({ ev: ev, data: data }); },
  on: function () {},
  mcp: {
    connected: false,
    call: async function (tool, args) {
      calls.push({ tool: tool, args: args });
      return { ok: true };
    },
  },
  commit: async function (label, ops) {
    commits.push({ label: label, ops: ops });
    for (var i = 0; i < ops.length; i++) {
      var op = ops[i];
      var h = HX.opHandlers[op.param];
      if (h && h.apply) h.apply(op, op.after);
      if (HX.isRegionOp(op)) await HX.sendRegionOp(op, op.after);
    }
  },
  undoLast: async function () {
    var entry = commits.pop();
    if (!entry) return;
    for (var i = entry.ops.length - 1; i >= 0; i--) {
      var op = entry.ops[i];
      var h = HX.opHandlers[op.param];
      if (h && h.apply) h.apply(op, op.before);
    }
  },
};
"""


def run_js(body: str) -> dict:
    src = STANDINS + "\n" + (DAW / "js" / "regions.js").read_text(encoding="utf-8") + "\n" + (
        "(async () => {\n" + body + "\n})().catch((e) => { console.error(e); process.exit(1); });\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(src)
        path = f.name
    try:
        r = subprocess.run(["node", path], capture_output=True, text=True, encoding="utf-8", check=False)
        if r.returncode != 0:
            raise AssertionError(f"node failed ({r.returncode}): {r.stderr}\n{r.stdout}")
        return json.loads(r.stdout.strip())
    finally:
        Path(path).unlink(missing_ok=True)


class TestClipCopyCutPasteAndLoop(unittest.TestCase):
    def test_copy_cut_paste_demo_and_undo(self):
        out = run_js(r"""
        // Copy MIDI clip with notes
        HX.S.ui.clipId = 'm1';
        HX.S.ui.trackId = 't3';
        var okCopy = HX.copyClip();
        var cbSnap = HX.S.clipboard ? { name: HX.S.clipboard.clip.name, notes: HX.S.clipboard.clip.notes.length, sourceTrackId: HX.S.clipboard.sourceTrackId } : null;

        // Paste onto selected track at playhead (16)
        HX.S.transport.pos = 16;
        var okPaste = HX.pasteClip();
        await new Promise((r) => setTimeout(r, 10));
        var countAfterPaste = tMidi.clips.length;
        var pastedStart = tMidi.clips[1] ? tMidi.clips[1].start : null;

        // Undo paste
        await HX.undoLast();
        var countAfterUndoPaste = tMidi.clips.length;

        // Cut audio clip
        HX.S.ui.clipId = 'r1';
        HX.S.ui.trackId = 't1';
        var okCut = HX.cutClip();
        await new Promise((r) => setTimeout(r, 10));
        var audioCountAfterCut = tAudio1.clips.length;

        // Undo cut
        await HX.undoLast();
        var audioCountAfterUndoCut = tAudio1.clips.length;

        console.log(JSON.stringify({
          okCopy, cbSnap, okPaste, countAfterPaste, pastedStart, countAfterUndoPaste,
          okCut, audioCountAfterCut, audioCountAfterUndoCut, toasts, calls
        }));
        """)
        self.assertTrue(out["okCopy"])
        self.assertEqual(out["cbSnap"], {"name": "Chords", "notes": 1, "sourceTrackId": "t3"})
        self.assertTrue(out["okPaste"])
        self.assertEqual(out["countAfterPaste"], 2)
        self.assertEqual(out["pastedStart"], 16)
        self.assertEqual(out["countAfterUndoPaste"], 1)
        self.assertTrue(out["okCut"])
        self.assertEqual(out["audioCountAfterCut"], 0)
        self.assertEqual(out["audioCountAfterUndoCut"], 1)
        self.assertEqual(out["calls"], [])
        self.assertTrue(any("Copied Chords" in t for t in out["toasts"]))
        self.assertTrue(any("Cut Verse" in t for t in out["toasts"]))

    def test_paste_live_engine_calls_region_copy_to_sample(self):
        out = run_js(r"""
        HX.mcp.connected = true;
        HX.S.ui.clipId = 'r1';
        HX.S.ui.trackId = 't1';
        HX.copyClip();
        HX.S.ui.trackId = 't2';
        HX.S.transport.pos = 12;
        HX.pasteClip();
        await new Promise((r) => setTimeout(r, 10));
        console.log(JSON.stringify({ calls, t2Count: tAudio2.clips.length }));
        """)
        self.assertEqual(out["t2Count"], 1)
        self.assertEqual(len(out["calls"]), 1)
        self.assertEqual(out["calls"][0]["tool"], "region_copy_to_sample")
        self.assertEqual(out["calls"][0]["args"]["regionId"], "r1")
        self.assertEqual(out["calls"][0]["args"]["trackId"], "t2")
        # 12 beats at 120 bpm, 48000 Hz = 6 sec = 288000 samples
        self.assertEqual(out["calls"][0]["args"]["sample"], 288000)

    def test_clip_loop_demo_undo_and_live_unroll(self):
        out = run_js(r"""
        // Demo mode: toggle loop on (x2), then set x3, then undo back to x2, then undo back to unlooped
        HX.S.ui.clipId = 'r1';
        HX.toggleClipLoop('r1');
        await new Promise((r) => setTimeout(r, 10));
        var afterToggle = { loop: tAudio1.clips[0].loop, len: tAudio1.clips[0].len, repeats: tAudio1.clips[0].loopRepeats, base: tAudio1.clips[0].loopBaseLen };

        HX.setClipLoop('r1', true, 3);
        await new Promise((r) => setTimeout(r, 10));
        var after3 = { loop: tAudio1.clips[0].loop, len: tAudio1.clips[0].len, repeats: tAudio1.clips[0].loopRepeats };

        await HX.undoLast();
        var afterUndo3 = { loop: tAudio1.clips[0].loop, len: tAudio1.clips[0].len, repeats: tAudio1.clips[0].loopRepeats };

        await HX.undoLast();
        var afterUndoAll = { loop: tAudio1.clips[0].loop, len: tAudio1.clips[0].len, repeats: tAudio1.clips[0].loopRepeats };

        // Live engine: unroll x3 -> 2 region_copy_to_sample calls at start+8 and start+16
        HX.mcp.connected = true;
        HX.setClipLoop('r1', true, 3);
        await new Promise((r) => setTimeout(r, 10));

        console.log(JSON.stringify({ afterToggle, after3, afterUndo3, afterUndoAll, calls }));
        """)
        self.assertEqual(out["afterToggle"], {"loop": True, "len": 16, "repeats": 2, "base": 8})
        self.assertEqual(out["after3"], {"loop": True, "len": 24, "repeats": 3})
        self.assertEqual(out["afterUndo3"], {"loop": True, "len": 16, "repeats": 2})
        self.assertEqual(out["afterUndoAll"], {"loop": False, "len": 8, "repeats": 1})
        self.assertEqual(len(out["calls"]), 2)
        self.assertEqual(out["calls"][0]["tool"], "region_copy_to_sample")
        self.assertEqual(out["calls"][1]["tool"], "region_copy_to_sample")
        # r1 starts at beat 4, baseLen 8 -> repeats at beat 12 (288000) and beat 20 (480000)
        self.assertEqual(out["calls"][0]["args"]["sample"], 288000)
        self.assertEqual(out["calls"][1]["args"]["sample"], 480000)

    def test_unloop_removes_the_engine_copies_the_loop_made(self):
        # QA v1.0.3: Unloop sent nothing, so the copies Loop x3 made stayed in the engine
        out = run_js(r"""
        HX.mcp.connected = true;
        HX.setClipLoop('r1', true, 3);
        await new Promise((r) => setTimeout(r, 10));
        calls.length = 0;
        // the engine's regions after the loop: r1 at beat 4, its copies at beats 12 and 20, another clip at beat 40
        HX.mcp.trackRegions = async function (id) {
          calls.push({ tool: 'track_get_regions', args: { id: id } });
          return { regions: [
            { regionId: 'r1', startSample: 96000 }, { regionId: 'c1', startSample: 288000 },
            { regionId: 'c2', startSample: 480000 }, { regionId: 'other', startSample: 960000 },
          ] };
        };
        HX.setClipLoop('r1', false);
        await new Promise((r) => setTimeout(r, 10));
        var c = tAudio1.clips[0];
        var undoName = HX.opHandlers.regionLoop.undo(commits[commits.length - 1].ops[0], commits[commits.length - 1].ops[0].after);
        console.log(JSON.stringify({ calls, loop: c.loop, len: c.len, undoName }));
        """)
        self.assertFalse(out["loop"])
        self.assertEqual(out["len"], 8)
        removed = [c["args"]["region_id"] for c in out["calls"] if c["tool"] == "region_remove"]
        self.assertEqual(removed, ["c1", "c2"])
        self.assertEqual(out["undoName"], ["remove region", "remove region"])   # one engine step per removed copy

    def test_engine_undo_takes_every_step_an_op_names(self):
        # a Loop x3 is two engine steps ("copy region" twice), a captured clip two ("add midi region" + "import midi json"):
        # one history entry undoes and redoes all of them, and a wrong step name puts back the ones already taken
        out = run_js(r"""
        HX.mcp.connected = true;
        HX.refreshRegions = async function () {};
        var stack = ['add midi region', 'import midi json'], redo = [];
        HX.mcp.call = async function (tool, args) {
          calls.push({ tool: tool, args: args });
          if (tool === 'session_undo') { var n = stack.pop(); redo.push(n); return { undoDepthBefore: stack.length + 1, undoDepthAfter: stack.length, nextRedo: n }; }
          if (tool === 'session_redo') { var m = redo.pop(); stack.push(m); return { redoDepthBefore: redo.length + 1, redoDepthAfter: redo.length, nextUndo: m }; }
          return {};
        };
        HX.opHandlers.capTest = { undo: ['import midi json', 'add midi region'] };
        var entry = { label: 'Capture', ops: [{ trackId: 't3', param: 'capTest', key: 'x', before: null, after: {} }] };
        var u = await HX.engineUndo(entry, 'undo');
        var afterUndo = stack.slice();
        var r = await HX.engineUndo(entry, 'redo');
        var afterRedo = stack.slice();
        stack = ['copy region', 'import midi json']; redo = [];
        var bad = await HX.engineUndo(entry, 'undo');
        console.log(JSON.stringify({ u: u, r: r, afterUndo: afterUndo, afterRedo: afterRedo, bad: bad, afterBad: stack }));
        """)
        self.assertTrue(out["u"])
        self.assertEqual(out["afterUndo"], [])
        self.assertTrue(out["r"])
        self.assertEqual(out["afterRedo"], ["add midi region", "import midi json"])
        self.assertFalse(out["bad"])
        self.assertEqual(out["afterBad"], ["copy region", "import midi json"])   # nothing left half undone

    def test_ui_shortcuts_and_docs_wired(self):
        arrange = (DAW / "js" / "arrange.js").read_text(encoding="utf-8")
        devices = (DAW / "js" / "devices.js").read_text(encoding="utf-8")
        shortcuts = (DAW / "js" / "shortcuts.js").read_text(encoding="utf-8")
        wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        app_md = (ROOT / "docs" / "APP.md").read_text(encoding="utf-8")

        self.assertIn("hasTextSel()", arrange)
        self.assertIn("HX.copyClip", arrange)
        self.assertIn("HX.cutClip", arrange)
        self.assertIn("HX.pasteClip", arrange)
        self.assertIn("c.loopBaseLen", arrange)
        self.assertIn("clipLoopBtn", devices)
        self.assertIn("clipLoopRepeats", devices)
        self.assertIn("Mod+C", shortcuts)
        self.assertIn("Mod+X", shortcuts)
        self.assertIn("Mod+V", shortcuts)
        self.assertIn("region_copy_to_sample", wiki)
        self.assertIn("region_copy_to_sample", app_md)


if __name__ == "__main__":
    unittest.main()
