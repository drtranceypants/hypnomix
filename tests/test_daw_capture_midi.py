"""Tests for Ableton Live 12 Computer MIDI Keyboard & Capture MIDI (r36)."""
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
    res = subprocess.run([node], input=script, capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout.strip())


BASE_JS = f"""
const fs = require('fs');
global.window = global;
global.HX = {{
  S: {{
    session: {{
      tempo: 120,
      lengthBeats: 64,
      tracks: [
        {{ id: 't-audio', name: 'Audio 1', kind: 'audio', clips: [] }},
        {{ id: 't-midi', name: 'Keys', kind: 'midi', clips: [] }},
      ],
      returns: [],
      master: {{ id: 'master', name: 'Master', kind: 'master', isMaster: true, clips: [] }},
    }},
    ui: {{ trackId: 't-midi', clipId: null }},
    history: [],
    future: [],
  }},
  T: {{ playing: false, rec: false, stopBeat: 8, anchorBeat: 8 }},
  allTracks() {{
    const s = this.S.session;
    return s ? [...s.tracks, ...(s.returns || []), s.master].filter(Boolean) : [];
  }},
  track(id) {{ return this.allTracks().find((t) => t.id === id) || null; }},
  pos() {{ return this.T.playing ? this.T.anchorBeat : this.T.stopBeat; }},
  modalOpen() {{ return !!this._modal; }},
  noEngineScreen() {{ return false; }},
  emitted: [],
  emit(ev) {{ this.emitted.push(ev); }},
  toasts: [],
  toast(msg) {{ this.toasts.push(msg); }},
  previews: [],
  mcp: {{
    connected: true,
    call(tool, args) {{
      global.HX.previews.push({{ tool, args }});
      return Promise.resolve(args);
    }},
  }},
  commit(label, ops) {{
    ops.forEach((o) => {{
      const h = this.opHandlers[o.param];
      if (h && h.apply) h.apply(o, o.after);
    }});
    this.S.history.push({{ label, ops }});
    this.S.future = [];
    return Promise.resolve();
  }},
  undo() {{
    const entry = this.S.history.pop();
    if (!entry) return;
    entry.ops.forEach((o) => {{
      const h = this.opHandlers[o.param];
      if (h && h.apply) h.apply(o, o.before);
    }});
    this.S.future.push(entry);
  }},
  redo() {{
    const entry = this.S.future.pop();
    if (!entry) return;
    entry.ops.forEach((o) => {{
      const h = this.opHandlers[o.param];
      if (h && h.apply) h.apply(o, o.after);
    }});
    this.S.history.push(entry);
  }},
}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/capture_midi.js'))}, 'utf8'));
"""


class TestDawCaptureMidi(unittest.TestCase):
    def test_index_html_has_buttons_and_script(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="btnMidiKbd"', html)
        self.assertIn('id="btnCaptureMidi"', html)
        self.assertIn('<script src="js/capture_midi.js"></script>', html)

    def test_qwerty_mapping_octave_and_velocity(self):
        out = _run_node(BASE_JS + """
const K = HX.midiKbd;
const keys = ['a','w','s','e','d','f','t','g','y','h','u','j','k'];
const defaultPitches = keys.map((k) => K.pitchForKey(k));

K.setOctave(0);
const oct0C = K.pitchForKey('a');
K.shiftOctave(-5);
const octMin = K.octave;

K.setOctave(7);
const oct7C = K.pitchForKey('a');
K.shiftOctave(5);
const octMax = K.octave;

K.setVelocity(100);
K.shiftVelocity(-100);
const velMin = K.velocity;
K.shiftVelocity(200);
const velMax = K.velocity;

console.log(JSON.stringify({
  defaultOct: K.DEFAULT_OCTAVE,
  defaultPitches,
  oct0C, octMin, oct7C, octMax, velMin, velMax
}));
""")
        self.assertEqual(out["defaultOct"], 3)
        self.assertEqual(out["defaultPitches"], [48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60])
        self.assertEqual(out["oct0C"], 12)
        self.assertEqual(out["octMin"], 0)
        self.assertEqual(out["oct7C"], 96)
        self.assertEqual(out["octMax"], 7)
        self.assertEqual(out["velMin"], 20)
        self.assertEqual(out["velMax"], 127)

    def test_preview_and_rolling_30s_buffer_and_input_guard(self):
        out = _run_node(BASE_JS + """
const K = HX.midiKbd;
let now = 10000;
K._setNowFn(() => now);
K.setEnabled(true);

const mkEvt = (key, extra) => Object.assign({
  key, metaKey: false, ctrlKey: false, altKey: false, repeat: false,
  target: { tagName: 'DIV' },
  prevented: false, stopped: false,
  preventDefault() { this.prevented = true; },
  stopImmediatePropagation() { this.stopped = true; },
}, extra || {});

// Ignored when typing in an input
const inpEvt = mkEvt('a', { target: { tagName: 'INPUT' } });
const handledInput = K.handleKeyDown(inpEvt);

// Ignored when modal is open
HX._modal = true;
const handledModal = K.handleKeyDown(mkEvt('a'));
HX._modal = false;

// Play note 'a' at t=10000, release at t=10500
const e1 = mkEvt('a');
const handledA = K.handleKeyDown(e1);
// Key repeat should not fire another preview
K.handleKeyDown(mkEvt('a', { repeat: true }));
now = 10500;
K.handleKeyUp(mkEvt('a'));

// Advance 35s (> 30s window) and play 'd' (E3 = 52)
now = 45000;
K.handleKeyDown(mkEvt('d'));
now = 45500;
K.handleKeyUp(mkEvt('d'));

const buf = K.getBuffer(45500);
console.log(JSON.stringify({
  handledInput,
  handledModal,
  handledA,
  prevented: e1.prevented,
  stopped: e1.stopped,
  previewCount: HX.previews.length,
  previewTools: HX.previews.map((p) => p.tool),
  previewNotes: HX.previews.map((p) => p.args.note),
  bufPitches: buf.map((n) => n.pitch),
}));
""")
        self.assertFalse(out["handledInput"])
        self.assertFalse(out["handledModal"])
        self.assertTrue(out["handledA"])
        self.assertTrue(out["prevented"])
        self.assertTrue(out["stopped"])
        self.assertEqual(out["previewCount"], 2)
        self.assertEqual(out["previewTools"], ["midi_note_preview", "midi_note_preview"])
        self.assertEqual(out["previewNotes"], [48, 52])
        # First note at 10500ms was pruned after 30s window at 45500ms
        self.assertEqual(out["bufPitches"], [52])

    def test_capture_midi_creates_clip_and_is_single_undo_step(self):
        out = _run_node(BASE_JS + """
(async () => {
  const K = HX.midiKbd;
  let now = 50000;
  K._setNowFn(() => now);
  K.setEnabled(true);

  // Play C3 (48) for 500ms (= 1 beat at 120 BPM) and E3 (52) 500ms later for 500ms
  K.noteOn('a', { now: 50000 });
  K.noteOff('a', { now: 50500 });
  K.noteOn('d', { now: 50500 });
  K.noteOff('d', { now: 51000 });

  // Capture at playhead = 8 beats, with recording = false
  const clip = await HX.captureMidi.capture({ now: 51500 });
  const midiTrack = HX.track('t-midi');
  const afterCaptureCount = midiTrack.clips.length;
  const clipIdAfterCapture = HX.S.ui.clipId;
  const historyLen = HX.S.history.length;
  const historyLabel = HX.S.history[0].label;

  // Undo removes the clip in one step
  HX.undo();
  const afterUndoCount = midiTrack.clips.length;
  const clipIdAfterUndo = HX.S.ui.clipId;

  // Redo restores the clip in one step
  HX.redo();
  const afterRedoCount = midiTrack.clips.length;
  const clipIdAfterRedo = HX.S.ui.clipId;

  // Selecting audio track refuses capture
  HX.S.ui.trackId = 't-audio';
  const audioRes = await HX.captureMidi.capture({ now: 51600 });

  console.log(JSON.stringify({
    clipId: clip.id,
    clipKind: clip.kind,
    clipStart: clip.start,
    clipLen: clip.len,
    notes: clip.notes.map((n) => ({ pitch: n.pitch, t: n.t, len: n.len, vel: n.vel })),
    afterCaptureCount,
    clipIdAfterCapture,
    historyLen,
    historyLabel,
    afterUndoCount,
    clipIdAfterUndo,
    afterRedoCount,
    clipIdAfterRedo,
    audioRes,
    audioClips: HX.track('t-audio').clips.length,
  }));
})();
""")
        self.assertEqual(out["clipKind"], "midi")
        self.assertEqual(out["clipStart"], 8)
        self.assertEqual(out["clipLen"], 4)
        self.assertEqual(
            out["notes"],
            [
                {"pitch": 48, "t": 0, "len": 1, "vel": 100},
                {"pitch": 52, "t": 1, "len": 1, "vel": 100},
            ],
        )
        self.assertEqual(out["afterCaptureCount"], 1)
        self.assertEqual(out["clipIdAfterCapture"], out["clipId"])
        self.assertEqual(out["historyLen"], 1)
        self.assertIn("Capture MIDI", out["historyLabel"])
        self.assertEqual(out["afterUndoCount"], 0)
        self.assertIsNone(out["clipIdAfterUndo"])
        self.assertEqual(out["afterRedoCount"], 1)
        self.assertEqual(out["clipIdAfterRedo"], out["clipId"])
        self.assertIsNone(out["audioRes"])
        self.assertEqual(out["audioClips"], 0)

    def test_capture_midi_makes_a_real_engine_region(self):
        # QA v1.0.3: the op had no engine call, so the next region re-read (right after the commit) wiped the clip
        out = _run_node(BASE_JS + """
(async () => {
  const K = HX.midiKbd;
  K._setNowFn(() => 50000);
  K.setEnabled(true);
  K.noteOn('a', { now: 50000 });
  K.noteOff('a', { now: 50500 });
  K.noteOn('d', { now: 50500 });
  K.noteOff('d', { now: 51000 });
  HX.S.session.sampleRate = 48000;
  const midiTrack = HX.track('t-midi');
  midiTrack.real = true;
  const calls = [];
  HX.mcp.call = (tool, args) => { calls.push({ tool, args }); return Promise.resolve({ createdRegion: true, region: { regionId: '9001' } }); };
  const clip = await HX.captureMidi.capture({ now: 51500 });
  const op = HX.S.history[0].ops[0];
  const h = HX.opHandlers.midiClipCapture;
  const desc = h.call(op, op.after);
  await h.send(op, op.after);
  // a demo (mock) track is never sent
  const before = calls.length;
  midiTrack.real = false;
  await h.send(op, op.after);
  console.log(JSON.stringify({
    undo: h.undo, desc, calls, clipId: HX.S.ui.clipId, mockSent: calls.length - before, clipStart: clip.start,
    undoSends: h.call(op, op.before),
  }));
})();
""")
        self.assertEqual(out["undo"], ["import midi json", "add midi region"])   # the engine's own steps, last first (session_undo checks them)
        self.assertEqual(len(out["calls"]), 1)
        c = out["calls"][0]
        self.assertEqual(c["tool"], "midi_note_import_json_to_new_region_samples")
        self.assertEqual(c["args"]["trackId"], "t-midi")
        self.assertEqual(c["args"]["startSample"], 8 * 24000)          # beat 8 at 120 bpm, 48 kHz
        self.assertEqual(c["args"]["endSample"], (8 + 4) * 24000)
        self.assertEqual([e["n"] for e in c["args"]["midi"]["midi_events"]], [48, 52])
        self.assertEqual(out["desc"]["tool"], c["tool"])
        self.assertEqual(out["clipId"], "9001")                        # the engine's region stays selected
        self.assertEqual(out["mockSent"], 0)
        self.assertIsNone(out["undoSends"])

    def test_capture_midi_never_mentions_hx_state(self):
        src = (ROOT / "js/capture_midi.js").read_text(encoding="utf-8")
        self.assertNotIn("HX.state", src)

    def test_capture_midi_works_with_hx_s_and_hx_t_fallbacks(self):
        out = _run_node(BASE_JS + """
(async () => {
  // Remove HX.track and HX.pos so capture_midi exercises HX.allTracks(), HX.S, and HX.T directly
  delete HX.track;
  delete HX.pos;
  HX.S.session.tempo = 60;
  HX.T.playing = false;
  HX.T.stopBeat = 12;

  // When no track is selected, previewTrackId falls back to first MIDI track via HX.allTracks()
  HX.S.ui.trackId = null;
  const K = HX.midiKbd;
  K.setEnabled(true);
  K.noteOn('a', { now: 1000 });
  K.noteOff('a', { now: 2000 });
  const fallbackPreviewTrack = HX.previews[0].args.track_id;

  // Select the MIDI track and capture without HX.track / HX.pos
  HX.S.ui.trackId = 't-midi';
  const clip = await HX.captureMidi.capture({ now: 2100 });
  const got = HX.opHandlers.midiClipCapture.get({ trackId: 't-midi', key: clip.id });

  // While playing, playhead fallback uses HX.T.anchorBeat
  HX.T.playing = true;
  HX.T.anchorBeat = 24;
  const clipPlaying = await HX.captureMidi.capture({ now: 2200 });

  console.log(JSON.stringify({
    fallbackPreviewTrack,
    clipStart: clip.start,
    noteLenAt60Bpm: clip.notes[0].len,
    gotClipId: got && got.clip && got.clip.id,
    clipId: clip.id,
    playingStart: clipPlaying.start,
  }));
})();
""")
        self.assertEqual(out["fallbackPreviewTrack"], "t-midi")
        self.assertEqual(out["clipStart"], 12)
        self.assertEqual(out["noteLenAt60Bpm"], 1)
        self.assertEqual(out["gotClipId"], out["clipId"])
        self.assertEqual(out["playingStart"], 24)


if __name__ == "__main__":
    unittest.main()
