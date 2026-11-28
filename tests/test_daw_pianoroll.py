"""Tests for the DAW view's MIDI note loading and piano roll (regions.js, mock.js, pianoroll.js).

Runs the real page scripts in Node (or skips if node is unavailable) against the extended
mock MIDI engine in hypnomix/app/daw/js/mock.js.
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
    res = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout.strip())


HARNESS = f"""
const fs = require('fs');
const path = require('path');

/* Minimal browser/DOM stubs for regions.js, mock.js, pianoroll.js */
const listeners = {{}};
const docListeners = {{}};
const activeElRef = {{ current: null }};

function makeEl(tag) {{
  const el = {{
    tagName: (tag || 'DIV').toUpperCase(),
    style: {{}},
    dataset: {{}},
    children: [],
    textContent: '',
    value: '',
    isConnected: true,
    isContentEditable: false,
    clientWidth: 400,
    clientHeight: 160,
    _listeners: {{}},
    addEventListener(ev, fn) {{ (this._listeners[ev] = this._listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{ this._listeners[ev] = (this._listeners[ev] || []).filter((f) => f !== fn); }},
    dispatchEvent(ev) {{ (this._listeners[ev.type] || []).forEach((fn) => fn(ev)); }},
    append(...kids) {{ kids.forEach((k) => this.children.push(k)); }},
    contains(other) {{ return other === this || this.children.some((c) => c && c.contains && c.contains(other)); }},
    focus() {{ activeElRef.current = this; this.dispatchEvent({{ type: 'focusin', target: this }}); }},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: this.clientWidth, height: this.clientHeight }}; }},
    setPointerCapture() {{}},
    getContext() {{
      return {{
        fillStyle: '', strokeStyle: '', lineWidth: 1, globalAlpha: 1, font: '',
        fillRect() {{}}, strokeRect() {{}}, fillText() {{}}, clearRect() {{}},
        setTransform() {{}}, beginPath() {{}}, moveTo() {{}}, lineTo() {{}}, stroke() {{}},
      }};
    }},
  }};
  return el;
}}

global.window = global;
global.performance = {{ now: () => Date.now() }};
global.requestAnimationFrame = (fn) => fn();
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{
  get activeElement() {{ return activeElRef.current; }},
  addEventListener(ev, fn) {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
  dispatchEvent(ev) {{ (docListeners[ev.type] || []).forEach((fn) => fn(ev)); }},
}};

const evBus = {{}};
const toasts = [];
let modalOpenFlag = false;
let noEngineFlag = false;

global.HX = {{
  S: {{
    session: {{ name: 'Demo', tempo: 120, sig: [4, 4], sampleRate: 48000, lengthBeats: 32, tracks: [], returns: [], master: null }},
    ui: {{ trackId: 't1', clipId: 'r1', bottom: 'clip', zoom: 16, scrollX: 0 }},
    history: [],
    future: [],
  }},
  on(ev, fn) {{ (evBus[ev] = evBus[ev] || []).push(fn); }},
  emit(ev, data) {{ (evBus[ev] || []).forEach((fn) => fn(data)); }},
  onFrame() {{}},
  log() {{}},
  toast(msg) {{ toasts.push(msg); }},
  hash(s) {{ let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return h; }},
  rng() {{ return () => 0.5; }},
  css() {{ return '#888'; }},
  fitCanvas(cv) {{ return cv.getContext('2d'); }},
  dbToGain(db) {{ return Math.pow(10, db / 20); }},
  modalOpen: () => modalOpenFlag,
  noEngineScreen: () => noEngineFlag,
  editBlocked: () => null,
  arrange: {{ dirty: false }},
  h(sel, attrs, ...kids) {{
    const tag = sel.split(/[.#]/)[0] || 'div';
    const el = makeEl(tag);
    if (attrs) {{
      Object.keys(attrs).forEach((k) => {{
        if (k.startsWith('on') && typeof attrs[k] === 'function') el.addEventListener(k.slice(2), attrs[k]);
        else el[k] = attrs[k];
      }});
    }}
    kids.forEach((k) => {{ if (typeof k === 'string') el.textContent += k; else if (k) el.children.push(k); }});
    return el;
  }},
  allTracks() {{ return HX.S.session.tracks; }},
  track(id) {{ return HX.S.session.tracks.find((t) => t.id === id); }},
  findClip(id) {{
    for (const t of HX.S.session.tracks) {{
      const c = t.clips.find((x) => x.id === id);
      if (c) return {{ track: t, clip: c }};
    }}
    return null;
  }},
  mcp: {{
    connected: true,
    call: async (tool, args) => mockEngine.call(tool, args),
  }},
  async commit(label, ops) {{
    for (const op of ops) {{
      const h = HX.opHandlers[op.param];
      h.apply(op, op.after);
      await HX.sendRegionOp(op, op.after);
    }}
  }},
}};

const rootDir = {json.dumps(str(ROOT / "js"))};
eval(fs.readFileSync(path.join(rootDir, 'mock.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'regions.js'), 'utf8'));
eval(fs.readFileSync(path.join(rootDir, 'pianoroll.js'), 'utf8'));

const mockEngine = HX.createMockMidiEngine({{
  r1: [
    {{ noteId: 'n1', note: 60, velocity: 96, channel: 3, startRegionBeats: 0.13, lengthBeats: 1.0 }},
    {{ noteId: 'n2', note: 64, velocity: 80, channel: 4, startRegionBeats: 1.5, lengthBeats: 0.5 }},
  ],
}});

const track = {{ id: 't1', name: 'Keys', kind: 'midi', color: '#8eaab8', real: true, clips: [] }};
const clip = HX.regionToClip({{ regionId: 'r1', name: 'Lead', type: 'midi', startSample: 0, lengthSamples: 48000 * 8 }}, 48000, 120, 'Demo');
track.clips.push(clip);
HX.S.session.tracks.push(track);
"""


class PianoRollTests(unittest.TestCase):
    def test_load_gestures_mpe_refusal_and_keyboard(self):
        script = HARNESS + """
(async () => {
  const out = {};

  /* 1. Load real MIDI notes via midi_note_list and check mapping (including noteId & MPE channel) */
  await HX.loadClipNotes(clip);
  out.loaded = clip.notes.map((n) => ({ noteId: n.noteId, t: n.t, len: n.len, pitch: n.pitch, vel: n.vel, channel: n.channel }));
  out.listCalls = mockEngine.calls.filter((c) => c.tool === 'midi_note_list').length;

  /* Mount piano roll */
  const container = makeEl('div');
  HX.pianoRoll.mount(container, track, clip);
  const prRoot = HX.pianoRoll.state.root;
  prRoot.focus();

  /* Select n1 (MPE channel 3, off-grid start 0.13) */
  HX.pianoRoll.state.selected = new Set(['n1']);

  /* 2. Move with Alt/Cmd bypass (no auto-quantise) -> 1 midi_note_edit call, MPE channel preserved */
  mockEngine.calls.length = 0;
  await HX.pianoRoll.moveSelected(0.25, 2, { metaKey: true });
  out.moveCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list');
  out.afterMoveN1 = clip.notes.find((n) => n.noteId === 'n1');

  /* 3. Resize right edge -> 1 midi_note_edit call, MPE channel preserved */
  mockEngine.calls.length = 0;
  await HX.pianoRoll.resizeSelected(0.5, { altKey: true });
  out.resizeCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list');
  out.afterResizeN1 = clip.notes.find((n) => n.noteId === 'n1');

  /* 4. Transpose via ArrowUp (keyboard focus) -> 1 midi_note_edit call */
  mockEngine.calls.length = 0;
  let prevented = false;
  document.dispatchEvent({ type: 'keydown', key: 'ArrowUp', shiftKey: false, metaKey: false, ctrlKey: false, preventDefault() { prevented = true; } });
  await new Promise((r) => setTimeout(r, 10));
  out.arrowPrevented = prevented;
  out.transposeCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list');
  out.afterTransposeN1 = clip.notes.find((n) => n.noteId === 'n1');

  /* 5. Velocity adjustment -> 1 midi_note_edit call, MPE channel preserved */
  mockEngine.calls.length = 0;
  await HX.pianoRoll.adjustVelocitySelected(10);
  out.velCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list');
  out.afterVelN1 = clip.notes.find((n) => n.noteId === 'n1');

  /* 6. Duplicate (Cmd+D) -> 1 midi_note_import_json_into_region call, preserving MPE channel 3 */
  mockEngine.calls.length = 0;
  document.dispatchEvent({ type: 'keydown', key: 'd', metaKey: true, ctrlKey: false, shiftKey: false, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 10));
  out.dupCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list');
  out.countAfterDup = clip.notes.length;

  /* 7. Draw on empty grid -> 1 midi_note_import_json_into_region call */
  mockEngine.calls.length = 0;
  await HX.pianoRoll.drawNewNote(4.1, 72, 0.5, { metaKey: true });
  out.drawCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list');
  out.countAfterDraw = clip.notes.length;

  /* 8. Delete (Delete key) -> 1 midi_note_edit call with delete: true */
  HX.pianoRoll.state.selected = new Set(['n2']);
  mockEngine.calls.length = 0;
  document.dispatchEvent({ type: 'keydown', key: 'Delete', metaKey: false, ctrlKey: false, shiftKey: false, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 10));
  out.delCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list');
  out.hasN2AfterDel = clip.notes.some((n) => n.noteId === 'n2');

  /* 9. Refused add+edit gesture -> 0 MCP calls, one-sentence refusal */
  mockEngine.calls.length = 0;
  toasts.length = 0;
  out.mixedResult = HX.pianoRoll.commitGesture(track, clip, 'Mixed', clip.notes, {
    edits: [{ noteId: 'n1', note: 65 }],
    added: [{ t: 2, len: 0.5, pitch: 67, vel: 90, channel: 1 }],
  });
  out.mixedCalls = mockEngine.calls.length;
  out.mixedToast = toasts[0] || '';

  /* 10. Keyboard ignored when modal is open or Tab is pressed */
  HX.pianoRoll.state.selected = new Set(['n1']);
  modalOpenFlag = true;
  mockEngine.calls.length = 0;
  document.dispatchEvent({ type: 'keydown', key: 'ArrowUp', shiftKey: false, metaKey: false, ctrlKey: false, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 10));
  out.modalCalls = mockEngine.calls.length;
  modalOpenFlag = false;

  let tabPrevented = false;
  document.dispatchEvent({ type: 'keydown', key: 'Tab', shiftKey: false, metaKey: false, ctrlKey: false, preventDefault() { tabPrevented = true; } });
  out.tabPrevented = tabPrevented;

  console.log(JSON.stringify(out));
})();
"""
        r = _run_node(script)

        # 1. Load & map
        self.assertEqual(r["listCalls"], 1)
        self.assertEqual(len(r["loaded"]), 2)
        self.assertEqual(r["loaded"][0], {"noteId": "n1", "t": 0.13, "len": 1.0, "pitch": 60, "vel": 96, "channel": 3})
        self.assertEqual(r["loaded"][1], {"noteId": "n2", "t": 1.5, "len": 0.5, "pitch": 64, "vel": 80, "channel": 4})

        # 2. Move (no auto-quantise, 1 call, channel preserved)
        self.assertEqual(len(r["moveCalls"]), 1)
        self.assertEqual(r["moveCalls"][0]["tool"], "midi_note_edit")
        self.assertAlmostEqual(r["afterMoveN1"]["t"], 0.38, places=4)
        self.assertEqual(r["afterMoveN1"]["pitch"], 62)
        self.assertEqual(r["afterMoveN1"]["channel"], 3)

        # 3. Resize right edge
        self.assertEqual(len(r["resizeCalls"]), 1)
        self.assertEqual(r["resizeCalls"][0]["tool"], "midi_note_edit")
        self.assertAlmostEqual(r["afterResizeN1"]["len"], 1.5, places=4)
        self.assertEqual(r["afterResizeN1"]["channel"], 3)

        # 4. Transpose via ArrowUp
        self.assertTrue(r["arrowPrevented"])
        self.assertEqual(len(r["transposeCalls"]), 1)
        self.assertEqual(r["transposeCalls"][0]["tool"], "midi_note_edit")
        self.assertEqual(r["afterTransposeN1"]["pitch"], 63)
        self.assertEqual(r["afterTransposeN1"]["channel"], 3)

        # 5. Velocity
        self.assertEqual(len(r["velCalls"]), 1)
        self.assertEqual(r["velCalls"][0]["tool"], "midi_note_edit")
        self.assertEqual(r["afterVelN1"]["vel"], 106)
        self.assertEqual(r["afterVelN1"]["channel"], 3)

        # 6. Duplicate (Cmd+D)
        self.assertEqual(len(r["dupCalls"]), 1)
        self.assertEqual(r["dupCalls"][0]["tool"], "midi_note_import_json_into_region")
        dup_note = r["dupCalls"][0]["args"]["midi"]["bars"][0]["notes"][0]
        self.assertEqual(dup_note["c"], 3)
        self.assertEqual(r["countAfterDup"], 3)

        # 7. Draw on empty grid
        self.assertEqual(len(r["drawCalls"]), 1)
        self.assertEqual(r["drawCalls"][0]["tool"], "midi_note_import_json_into_region")
        self.assertEqual(r["countAfterDraw"], 4)

        # 8. Delete
        self.assertEqual(len(r["delCalls"]), 1)
        self.assertEqual(r["delCalls"][0]["tool"], "midi_note_edit")
        self.assertEqual(r["delCalls"][0]["args"]["edits"], [{"noteId": "n2", "delete": True}])
        self.assertFalse(r["hasN2AfterDel"])

        # 9. Refused add+edit gesture
        self.assertTrue(r["mixedResult"]["refused"])
        self.assertEqual(r["mixedCalls"], 0)
        self.assertTrue(r["mixedToast"].endswith("."))

        # 10. Keyboard guards
        self.assertEqual(r["modalCalls"], 0)
        self.assertFalse(r["tabPrevented"])


if __name__ == "__main__":
    unittest.main()
