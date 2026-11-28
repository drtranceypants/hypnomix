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
const docCapture = {{}};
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
  addEventListener(ev, fn, capture) {{ (docListeners[ev] = docListeners[ev] || []).push(fn); if (capture === true) docCapture[ev] = (docCapture[ev] || 0) + 1; }},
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
    tools: ['midi_note_list', 'midi_note_edit', 'midi_note_import_json_into_region'],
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

  /* 2b. Snapped move of two off-grid notes keeps their spacing (one snapped delta, no per-note quantise) */
  HX.pianoRoll.state.selected = new Set(['n1', 'n2']);
  const gapBefore = clip.notes.find((n) => n.noteId === 'n2').t - clip.notes.find((n) => n.noteId === 'n1').t;
  mockEngine.calls.length = 0;
  await HX.pianoRoll.moveSelected(0.5, 0, {});
  const n1s = clip.notes.find((n) => n.noteId === 'n1'), n2s = clip.notes.find((n) => n.noteId === 'n2');
  out.snapMove = { calls: mockEngine.calls.filter((c) => c.tool !== 'midi_note_list').length, n1: n1s.t, gap: n2s.t - n1s.t, gapBefore };
  await HX.pianoRoll.moveSelected(-0.62, 0, { metaKey: true });
  HX.pianoRoll.state.selected = new Set(['n1']);

  /* 3. Resize right edge -> 1 midi_note_edit call, MPE channel preserved */
  mockEngine.calls.length = 0;
  await HX.pianoRoll.resizeSelected(0.5, { altKey: true });
  out.resizeCalls = mockEngine.calls.filter((c) => c.tool !== 'midi_note_list');
  out.afterResizeN1 = clip.notes.find((n) => n.noteId === 'n1');

  /* 4. Transpose via ArrowUp (keyboard focus) -> 1 midi_note_edit call */
  mockEngine.calls.length = 0;
  let prevented = false, stopped = false;
  document.dispatchEvent({ type: 'keydown', key: 'ArrowUp', shiftKey: false, metaKey: false, ctrlKey: false, preventDefault() { prevented = true; }, stopPropagation() { stopped = true; } });
  await new Promise((r) => setTimeout(r, 10));
  out.arrowPrevented = prevented;
  out.arrowStopped = stopped;
  out.captureOnly = docCapture.keydown === docListeners.keydown.length;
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
  out.dupReadBack = clip.notes.find((n) => n.noteId !== 'n1' && n.noteId !== 'n2');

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

        # 2b. a snapped move of a chord keeps its spacing
        self.assertEqual(r["snapMove"]["calls"], 1)
        self.assertAlmostEqual(r["snapMove"]["n1"], 1.0, places=4)
        self.assertAlmostEqual(r["snapMove"]["gap"], r["snapMove"]["gapBefore"], places=4)

        # 3. Resize right edge
        self.assertEqual(len(r["resizeCalls"]), 1)
        self.assertEqual(r["resizeCalls"][0]["tool"], "midi_note_edit")
        self.assertAlmostEqual(r["afterResizeN1"]["len"], 1.5, places=4)
        self.assertEqual(r["afterResizeN1"]["channel"], 3)

        # 4. Transpose via ArrowUp
        self.assertTrue(r["arrowPrevented"])
        self.assertTrue(r["arrowStopped"])
        self.assertTrue(r["captureOnly"])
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
        dup_midi = r["dupCalls"][0]["args"]["midi"]
        dup_note = dup_midi["midi_events"][0]
        self.assertEqual(dup_note["channel"], 3)
        # n1 after the edits starts at 0.38 and lasts 1.5 beats: the copy starts right after it, l in beats
        self.assertEqual(dup_note["bar"], 1)
        self.assertAlmostEqual(dup_note["b"], 1 + 0.38 + 1.5, places=4)
        self.assertAlmostEqual(dup_note["l"], 1.5, places=4)
        self.assertEqual(r["countAfterDup"], 3)
        self.assertEqual(r["dupReadBack"]["channel"], 3)
        self.assertAlmostEqual(r["dupReadBack"]["t"], 1.88, places=4)

        # 7. Draw on empty grid
        self.assertEqual(len(r["drawCalls"]), 1)
        self.assertEqual(r["drawCalls"][0]["tool"], "midi_note_import_json_into_region")
        self.assertEqual(r["countAfterDraw"], 4)
        draw_ev = r["drawCalls"][0]["args"]["midi"]["midi_events"][0]
        self.assertEqual(draw_ev["bar"], 2)
        self.assertAlmostEqual(draw_ev["b"], 1.1, places=4)
        self.assertEqual(draw_ev["n"], 72)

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


    def test_pointer_gestures_send_one_call_each(self):
        """A real drag (many pointermoves) sends ONE call on release; a cancelled drag sends none."""
        script = HARNESS + """
(async () => {
  const out = {};
  await HX.loadClipNotes(clip);
  const container = makeEl('div');
  HX.pianoRoll.mount(container, track, clip);
  const cv = HX.pianoRoll.state.gridCv;
  const st = HX.pianoRoll.state;
  const y60 = (127 - 60) * 12 - st.scrollY + 4;          /* inside the row of n1 (pitch 60, t 0.13, 1 beat) */
  const xn1 = 0.13 * st.zoom + 10;
  const tick = () => new Promise((r) => setTimeout(r, 10));
  const others = () => mockEngine.calls.filter((c) => c.tool !== 'midi_note_list');

  /* drag n1 one beat right in several moves, no snapping (cmd held) */
  mockEngine.calls.length = 0;
  cv.dispatchEvent({ type: 'pointerdown', button: 0, clientX: xn1, clientY: y60, pointerId: 1 });
  for (let i = 1; i <= 6; i++) cv.dispatchEvent({ type: 'pointermove', clientX: xn1 + i * st.zoom / 6, clientY: y60, metaKey: true });
  out.callsMidDrag = others().length;
  cv.dispatchEvent({ type: 'pointerup', clientX: xn1 + st.zoom, clientY: y60 });
  await tick();
  out.dragCalls = others();
  out.n1 = clip.notes.find((n) => n.noteId === 'n1');

  /* a cancelled drag: nothing sent, the note stays where it was */
  mockEngine.calls.length = 0;
  const xn1b = out.n1.t * st.zoom + 10;
  cv.dispatchEvent({ type: 'pointerdown', button: 0, clientX: xn1b, clientY: y60, pointerId: 2 });
  cv.dispatchEvent({ type: 'pointermove', clientX: xn1b + 2 * st.zoom, clientY: y60, metaKey: true });
  cv.dispatchEvent({ type: 'pointercancel' });
  cv.dispatchEvent({ type: 'pointerup', clientX: xn1b + 2 * st.zoom, clientY: y60 });
  await tick();
  out.cancelCalls = others().length;
  out.n1AfterCancel = clip.notes.find((n) => n.noteId === 'n1').t;

  /* draw on an empty spot: one import call; a cancelled draw leaves no draft note */
  mockEngine.calls.length = 0;
  const before = clip.notes.length;
  cv.dispatchEvent({ type: 'pointerdown', button: 0, clientX: 6 * st.zoom, clientY: 20, pointerId: 3 });
  cv.dispatchEvent({ type: 'pointercancel' });
  await tick();
  out.cancelDraw = { calls: others().length, count: clip.notes.length, before };
  /* a plain click on an empty spot only clears the selection: no note, no call */
  cv.dispatchEvent({ type: 'pointerdown', button: 0, clientX: 6 * st.zoom, clientY: 20, pointerId: 5 });
  cv.dispatchEvent({ type: 'pointerup', clientX: 6 * st.zoom, clientY: 20 });
  await tick();
  out.plainClick = { calls: others().length, count: clip.notes.length, selected: st.selected.size };
  cv.dispatchEvent({ type: 'pointerdown', button: 0, clientX: 6 * st.zoom, clientY: 20, pointerId: 4 });
  cv.dispatchEvent({ type: 'pointermove', clientX: 6.5 * st.zoom, clientY: 20 });
  cv.dispatchEvent({ type: 'pointermove', clientX: 7 * st.zoom, clientY: 20 });
  cv.dispatchEvent({ type: 'pointerup', clientX: 7 * st.zoom, clientY: 20 });
  await tick();
  out.drawCalls = others();
  out.countAfterDraw = clip.notes.length;
  console.log(JSON.stringify(out));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["callsMidDrag"], 0)
        self.assertEqual(len(r["dragCalls"]), 1)
        self.assertEqual(r["dragCalls"][0]["tool"], "midi_note_edit")
        self.assertEqual(len(r["dragCalls"][0]["args"]["edits"]), 1)
        self.assertNotIn("channel", r["dragCalls"][0]["args"]["edits"][0])
        self.assertAlmostEqual(r["n1"]["t"], 1.13, places=4)
        self.assertEqual(r["n1"]["channel"], 3)
        self.assertEqual(r["cancelCalls"], 0)
        self.assertAlmostEqual(r["n1AfterCancel"], 1.13, places=4)
        self.assertEqual(r["cancelDraw"]["calls"], 0)
        self.assertEqual(r["cancelDraw"]["count"], r["cancelDraw"]["before"])
        self.assertEqual(r["plainClick"], {"calls": 0, "count": r["cancelDraw"]["before"], "selected": 0})
        self.assertEqual(len(r["drawCalls"]), 1)
        self.assertEqual(r["drawCalls"][0]["tool"], "midi_note_import_json_into_region")
        ev = r["drawCalls"][0]["args"]["midi"]["midi_events"]
        self.assertEqual(len(ev), 1)
        self.assertAlmostEqual(ev[0]["l"], 1.0, places=4)
        self.assertEqual(r["countAfterDraw"], r["cancelDraw"]["before"] + 1)


class GridAutoFollowsTheArrangement(unittest.TestCase):
    def test_grid_auto_asks_the_arrangement_for_its_grid(self):
        script = HARNESS + """
const out = {};
HX.pianoRoll.state.grid = 'auto';
out.alone = HX.pianoRoll.pageGridBeats();                 /* no Arrangement grid: the zoom's own step (zoom 16) */
HX.arrange.snapBeats = () => 0.5;                         /* the Arrangement's grid button says 1/8 */
out.follows = HX.pianoRoll.pageGridBeats();
out.snapped = HX.pianoRoll.snapBeat(1.3);
HX.arrange.snapBeats = () => 1 / 3;                       /* 1/8 triplet */
out.triplet = HX.pianoRoll.pageGridBeats();
HX.pianoRoll.state.grid = '0.25';                         /* a size chosen in the piano roll wins */
out.own = HX.pianoRoll.pageGridBeats();
HX.pianoRoll.state.grid = 'off';
out.off = HX.pianoRoll.pageGridBeats();
console.log(JSON.stringify(out));
"""
        r = _run_node(script)
        self.assertEqual(r["alone"], 0.25)
        self.assertEqual(r["follows"], 0.5)
        self.assertEqual(r["snapped"], 1.5)
        self.assertAlmostEqual(r["triplet"], 1 / 3, places=6)
        self.assertEqual(r["own"], 0.25)
        self.assertEqual(r["off"], 0)

    def test_one_note_loader_serves_the_arrangement_and_the_piano_roll(self):
        s = (ROOT / "js" / "regions.js").read_text(encoding="utf-8")
        self.assertEqual(s.count("HX.loadClipNotes ="), 1)
        self.assertEqual(s.count("'midi_note_list'"), 2)        # the tool check and the one call


if __name__ == "__main__":
    unittest.main()
