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
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)


def _run_node(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True, encoding="utf-8",
        timeout=_timeouts.scaled(20),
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

    def test_mpe_channels_badge_confirm_and_demo(self):
        """MPE zone channel allocation, badge/tooltip, duplicate, busy fallback, confirm guard, and demo mode."""
        script = HARNESS + """
(async () => {
  const out = {};
  const tick = () => new Promise((r) => setTimeout(r, 15));
  let dirtyCount = 0;
  HX.markDirty = () => { dirtyCount++; };

  /* Helper: swap mock engine with custom MPE config */
  function useEngine(notesByRegion, mpeByTrack) {
    const eng = HX.createMockMidiEngine(notesByRegion, mpeByTrack);
    HX.mcp.call = async (tool, args) => {
      const READS = /(_get_|_get$|_list|_status|_describe)/;
      const res = eng.call(tool, args);
      if (!READS.test(tool) && HX.markDirty) HX.markDirty();
      return res;
    };
    return eng;
  }

  /* 1. Zone off: drawn note on ch 1, no badge, track_get_mpe does not mark dirty */
  const engOff = useEngine({ r1: [] }, {});
  clip.notes = [];
  clip.notesLoaded = true;
  dirtyCount = 0;
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  await tick();
  out.offMpeCalls = engOff.calls.filter((c) => c.tool === 'track_get_mpe').length;
  out.offDirtyAfterMount = dirtyCount;
  out.offBadge = { text: HX.pianoRoll.state.mpeEl.textContent, display: HX.pianoRoll.state.mpeEl.style.display };
  await HX.pianoRoll.drawNewNote(0, 60, 1, { metaKey: true });
  out.offDrawnCh = clip.notes[0].channel;

  /* 2. Demo mode (not connected): no track_get_mpe call, no badge, ch 1 */
  const engDemo = useEngine({ r1: [] }, { t1: { on: true, zone: 'lower', globalChannel: 1, memberChannels: [2, 3, 4] } });
  HX.mcp.connected = false;
  clip.notes = [];
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  await tick();
  out.demoMpeCalls = engDemo.calls.filter((c) => c.tool === 'track_get_mpe').length;
  out.demoBadge = { text: HX.pianoRoll.state.mpeEl.textContent, display: HX.pianoRoll.state.mpeEl.style.display };
  await HX.pianoRoll.drawNewNote(0, 60, 1, { metaKey: true });
  out.demoDrawnCh = clip.notes[0].channel;
  HX.mcp.connected = true;

  /* 3. Lower zone (global 1, members 2..16): empty -> 2, overlap -> 3, after both -> 2 */
  const lowerMembers = Array.from({ length: 15 }, (_, i) => i + 2);
  const engLower = useEngine({ r1: [] }, {
    t1: { on: true, zone: 'lower', members: 15, globalChannel: 1, memberChannels: lowerMembers },
  });
  clip.notes = [];
  dirtyCount = 0;
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  await tick();
  out.lowerDirtyAfterMount = dirtyCount;
  out.lowerBadge = {
    text: HX.pianoRoll.state.mpeEl.textContent,
    title: HX.pianoRoll.state.mpeEl.title,
    display: HX.pianoRoll.state.mpeEl.style.display,
  };
  await HX.pianoRoll.drawNewNote(0, 60, 1, { metaKey: true });
  await HX.pianoRoll.drawNewNote(0.5, 64, 1, { metaKey: true });
  await HX.pianoRoll.drawNewNote(2.0, 67, 1, { metaKey: true });
  out.lowerChannels = clip.notes.map((n) => n.channel);

  /* 4. Upper zone (global 16, members 15..1): never 16, first goes on 15 */
  const upperMembers = Array.from({ length: 15 }, (_, i) => 15 - i);
  const engUpper = useEngine({ r1: [] }, {
    t1: { on: true, zone: 'upper', members: 15, globalChannel: 16, memberChannels: upperMembers },
  });
  clip.notes = [];
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  await tick();
  out.upperBadge = {
    text: HX.pianoRoll.state.mpeEl.textContent,
    title: HX.pianoRoll.state.mpeEl.title,
  };
  await HX.pianoRoll.drawNewNote(0, 60, 1, { metaKey: true });
  await HX.pianoRoll.drawNewNote(0, 64, 1, { metaKey: true });
  out.upperChannels = clip.notes.map((n) => n.channel);

  /* 5. All members busy: earliest-ending member is used and 1 toast is shown */
  const smallMpe = { on: true, zone: 'lower', members: 2, globalChannel: 1, memberChannels: [2, 3] };
  toasts.length = 0;
  const busyNotes = [
    { noteId: 'a', t: 0, len: 4, pitch: 60, vel: 100, channel: 2 },
    { noteId: 'b', t: 0, len: 2, pitch: 64, vel: 100, channel: 3 },
  ];
  out.busyPicked = HX.pianoRoll.pickMemberChannel(busyNotes, 0.5, 1, smallMpe);
  out.busyToasts = toasts.slice();

  /* 6. Duplicate: keeps channel when free, moves when busy */
  const engDup = useEngine({
    r1: [
      { noteId: 'd1', note: 60, velocity: 90, channel: 2, startRegionBeats: 0, lengthBeats: 1 },
      { noteId: 'd2', note: 64, velocity: 90, channel: 3, startRegionBeats: 1, lengthBeats: 1 },
    ],
  }, { t1: { on: true, zone: 'lower', members: 15, globalChannel: 1, memberChannels: lowerMembers } });
  await HX.loadClipNotes(clip);
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  await tick();
  /* d1 (ch 2, [0,1)) duplicated to [1,2): ch 2 is free -> keeps ch 2 */
  HX.pianoRoll.state.selected = new Set(['d1']);
  await HX.pianoRoll.duplicateSelected();
  const dupFree = clip.notes.find((n) => n.noteId !== 'd1' && n.noteId !== 'd2');
  /* Now duplicate d2 (ch 3, [1,2)) when [2,3) already has a ch 3 note -> must move off ch 3 */
  const engDup2 = useEngine({
    r1: [
      { noteId: 'e1', note: 60, velocity: 90, channel: 3, startRegionBeats: 0, lengthBeats: 1 },
      { noteId: 'e2', note: 67, velocity: 90, channel: 3, startRegionBeats: 1, lengthBeats: 1 },
    ],
  }, { t1: { on: true, zone: 'lower', members: 15, globalChannel: 1, memberChannels: lowerMembers } });
  await HX.loadClipNotes(clip);
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  await tick();
  HX.pianoRoll.state.selected = new Set(['e1']);
  await HX.pianoRoll.duplicateSelected();
  const dupBusy = clip.notes.find((n) => n.noteId !== 'e1' && n.noteId !== 'e2');
  out.dupFreeCh = dupFree.channel;
  out.dupBusyCh = dupBusy.channel;

  /* 7. commitGesture channel-change guard: asks once, sends nothing on "no", restores before */
  const confirms = [];
  HX.confirm = async (title, body, okLabel) => {
    confirms.push({ title, body, okLabel });
    return false;
  };
  engDup2.calls.length = 0;
  const beforeNotes = clip.notes.map((n) => Object.assign({}, n));
  const afterNotes = clip.notes.map((n) => Object.assign({}, n, n.noteId === 'e1' ? { channel: 5 } : {}));
  const resNo = await HX.pianoRoll.commitGesture(track, clip, 'Change channel', beforeNotes, {
    edits: [{ noteId: 'e1', channel: 5 }],
    afterNotes,
  });
  out.confirmCount = confirms.length;
  out.confirmBody = confirms[0] ? confirms[0].body : '';
  out.confirmNoResult = resNo;
  out.confirmNoCalls = engDup2.calls.length;
  out.confirmNoRestoredCh = clip.notes.find((n) => n.noteId === 'e1').channel;

  /* Moves and transposes never ask and keep channels */
  confirms.length = 0;
  HX.pianoRoll.state.selected = new Set(['e1']);
  await HX.pianoRoll.moveSelected(0.25, 0, { metaKey: true });
  await HX.pianoRoll.transposeSelected(2);
  out.moveTransposeConfirms = confirms.length;
  out.moveTransposeCh = clip.notes.find((n) => n.noteId === 'e1').channel;

  console.log(JSON.stringify(out));
})();
"""
        r = _run_node(script)

        # 1. Zone off
        self.assertEqual(r["offMpeCalls"], 1)
        self.assertEqual(r["offDirtyAfterMount"], 0)
        self.assertEqual(r["offBadge"]["display"], "none")
        self.assertEqual(r["offDrawnCh"], 1)

        # 2. Demo mode
        self.assertEqual(r["demoMpeCalls"], 0)
        self.assertEqual(r["demoBadge"]["display"], "none")
        self.assertEqual(r["demoDrawnCh"], 1)

        # 3. Lower zone
        self.assertEqual(r["lowerDirtyAfterMount"], 0)
        self.assertEqual(r["lowerBadge"]["text"], "MPE")
        self.assertEqual(r["lowerBadge"]["title"], "MPE lower zone, 15 member channels")
        self.assertEqual(r["lowerBadge"]["display"], "")
        self.assertEqual(r["lowerChannels"], [2, 3, 2])

        # 4. Upper zone
        self.assertEqual(r["upperBadge"]["text"], "MPE")
        self.assertEqual(r["upperBadge"]["title"], "MPE upper zone, 15 member channels")
        self.assertEqual(r["upperChannels"], [15, 14])
        self.assertNotIn(16, r["upperChannels"])

        # 5. All members busy
        self.assertEqual(r["busyPicked"], 3)
        self.assertEqual(len(r["busyToasts"]), 1)

        # 6. Duplicate
        self.assertEqual(r["dupFreeCh"], 2)
        self.assertEqual(r["dupBusyCh"], 2)

        # 7. Confirm guard on channel change; moves/transposes never ask
        self.assertEqual(r["confirmCount"], 1)
        self.assertIn("1 note moves", r["confirmBody"])
        self.assertTrue(r["confirmNoResult"]["cancelled"])
        self.assertEqual(r["confirmNoCalls"], 0)
        self.assertEqual(r["confirmNoRestoredCh"], 3)
        self.assertEqual(r["moveTransposeConfirms"], 0)
        self.assertEqual(r["moveTransposeCh"], 3)

    def test_mpe_busy_fallback_and_one_duplicate_toast(self):
        """All members busy: only notes sounding over the span count; a duplicate shows one toast, not one per note."""
        script = HARNESS + """
(async () => {
  const out = {};
  const tick = () => new Promise((r) => setTimeout(r, 15));
  const mpe = { on: true, zone: 'lower', members: 2, globalChannel: 1, memberChannels: [2, 3] };
  /* ch 2 frees at beat 1 but has a later note at beat 8; ch 3 frees at beat 3: ch 2 frees first over the span */
  const notes = [
    { noteId: 'a', t: 0, len: 1, pitch: 60, vel: 100, channel: 2 },
    { noteId: 'a2', t: 8, len: 1, pitch: 60, vel: 100, channel: 2 },
    { noteId: 'b', t: 0, len: 3, pitch: 64, vel: 100, channel: 3 },
  ];
  out.picked = HX.pianoRoll.pickMemberChannel(notes, 0.5, 1, mpe, { quiet: true });

  const eng = HX.createMockMidiEngine({
    r1: [
      { noteId: 'h1', note: 60, velocity: 90, channel: 2, startRegionBeats: 0, lengthBeats: 4 },
      { noteId: 'h2', note: 64, velocity: 90, channel: 3, startRegionBeats: 0, lengthBeats: 4 },
      { noteId: 's1', note: 67, velocity: 90, channel: 2, startRegionBeats: 0, lengthBeats: 1 },
      { noteId: 's2', note: 71, velocity: 90, channel: 3, startRegionBeats: 0, lengthBeats: 1 },
    ],
  }, { t1: mpe });
  HX.mcp.call = async (tool, args) => eng.call(tool, args);
  await HX.loadClipNotes(clip);
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  await tick();
  toasts.length = 0;
  HX.pianoRoll.state.selected = new Set(['s1', 's2']);
  await HX.pianoRoll.duplicateSelected();
  out.dupToasts = toasts.slice();
  out.dupChannels = clip.notes.filter((n) => !/^(h1|h2|s1|s2)$/.test(String(n.noteId))).map((n) => n.channel);
  console.log(JSON.stringify(out));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["picked"], 2)
        self.assertEqual(len(r["dupToasts"]), 1)
        self.assertEqual(len(r["dupChannels"]), 2)
        for ch in r["dupChannels"]:
            self.assertIn(ch, (2, 3))

    def test_no_bare_confirm_in_pianoroll(self):
        """pianoroll.js must never call browser confirm(), only HX.confirm."""
        import re
        src = (ROOT / "js" / "pianoroll.js").read_text(encoding="utf-8")
        bare = re.findall(r"(?<![.\w])confirm\s*\(", src)
        self.assertEqual(bare, [])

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
        self.assertEqual(s.count("HX.mcp.call('midi_note_list'"), 1)   # one call: loadNotes and rereadNotes share its queue

    def test_sm04_duplicate_past_clip_end_extends_clip_and_keeps_notes_visible(self):
        """SM-04: duplicateSelected past c.len extends c.len via regionTrim so notesFromEngine matches midi_note_list."""
        script = HARNESS + """
(async () => {
  /* Make clip 4 beats long with note near end [3.0, 4.0) */
  const eng = HX.createMockMidiEngine({
    r1: [
      { noteId: 'a1', note: 60, velocity: 100, channel: 1, startRegionBeats: 0.0, lengthBeats: 1.0 },
      { noteId: 'a2', note: 64, velocity: 95, channel: 1, startRegionBeats: 3.0, lengthBeats: 1.0 },
    ],
  });
  const resizeCalls = [];
  HX.mcp.tools = ['midi_note_list', 'midi_note_edit', 'midi_note_import_json_into_region', 'region_resize_samples'];
  HX.mcp.call = async (tool, args) => {
    if (tool === 'region_resize_samples') {
      resizeCalls.push(args);
      return { regionId: args.regionId, startSample: args.startSample, lengthSamples: args.endSample - args.startSample };
    }
    return eng.call(tool, args);
  };
  const committed = [];
  const origCommit = HX.commit;
  HX.commit = async (label, ops) => {
    committed.push({ label, ops: ops.map((o) => ({ param: o.param, before: o.before, after: o.after })) });
    return origCommit(label, ops);
  };
  clip.len = 4;
  clip.lenS = 48000 * 2;
  await HX.loadClipNotes(clip);
  HX.pianoRoll.mount(makeEl('div'), track, clip);
  HX.pianoRoll.state.selected = new Set(['a2']);
  await HX.pianoRoll.duplicateSelected();
  const listRes = await HX.mcp.call('midi_note_list', { regionId: 'r1' });
  const lenAfterDup = clip.len;
  const visibleCount = clip.notes.length;
  const engCount = listRes.notes.length;
  const dupNote = clip.notes.find((n) => n.t >= 4.0);
  /* Undo simulation via opHandlers */
  const entry = committed[committed.length - 1];
  for (let i = entry.ops.length - 1; i >= 0; i--) {
    const o = entry.ops[i];
    HX.opHandlers[o.param].apply(Object.assign({ key: 'r1', trackId: 't1' }, o), o.before);
  }
  console.log(JSON.stringify({
    opParams: entry.ops.map((o) => o.param),
    resizeCalls,
    lenAfterDup,
    visibleCount,
    engCount,
    dupNote,
    lenAfterUndo: clip.len,
    countAfterUndo: clip.notes.length,
  }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["opParams"], ["regionTrim", "midiNotesImport"])
        self.assertEqual(len(r["resizeCalls"]), 1)
        self.assertEqual(r["lenAfterDup"], 5.0)
        self.assertEqual(r["visibleCount"], 3)
        self.assertEqual(r["engCount"], 3)
        self.assertIsNotNone(r["dupNote"])
        self.assertAlmostEqual(r["dupNote"]["t"], 4.0, places=4)
        self.assertAlmostEqual(r["dupNote"]["len"], 1.0, places=4)
        self.assertEqual(r["lenAfterUndo"], 4.0)
        self.assertEqual(r["countAfterUndo"], 2)

    def test_sm08_grid_auto_uses_pianoroll_zoom_not_arrange_zoom(self):
        """SM-08: Grid: Auto / adaptive uses Piano Roll pxPerBeat (state.zoom), not Arrangement S.ui.zoom."""
        script = HARNESS + """
const out = {};
/* Simulate Arrange in adaptive mode zoomed far out (S.ui.zoom = 4 -> 1 bar = 4 beats!) */
HX.S.ui.grid = 'adaptive';
HX.S.ui.triplet = false;
HX.S.ui.zoom = 4;
HX.arrange.snapBeats = (zoom) => {
  const z = zoom == null ? HX.S.ui.zoom : zoom;
  return z < 5 ? 4 : z < 16 ? 1 : 0.25;
};

HX.pianoRoll.state.grid = 'auto';
HX.pianoRoll.state.zoom = 48;
out.autoZoom48 = HX.pianoRoll.pageGridBeats();
out.pxPerBeatGetter = HX.pianoRoll.state.pxPerBeat;

HX.pianoRoll.state.grid = 'adaptive';
out.adaptiveZoom48 = HX.pianoRoll.pageGridBeats();

HX.pianoRoll.state.pxPerBeat = 160;
out.zoom160 = HX.pianoRoll.pageGridBeats();

HX.pianoRoll.state.zoom = 10;
out.zoom10 = HX.pianoRoll.pageGridBeats();

/* Fixed Arrangement grid (e.g. 1/8) is still followed when Arrange is not adaptive */
HX.S.ui.grid = '1/8';
HX.arrange.snapBeats = () => 0.5;
HX.pianoRoll.state.grid = 'auto';
HX.pianoRoll.state.zoom = 48;
out.fixedArrange = HX.pianoRoll.pageGridBeats();

/* Quantize in Grid: Auto with Arrange zoomed out (zoom=4) uses Piano Roll zoom (48 -> 1/16) */
HX.S.ui.grid = 'adaptive';
HX.S.ui.zoom = 4;
HX.arrange.snapBeats = (zoom) => {
  const z = zoom == null ? HX.S.ui.zoom : zoom;
  return z < 5 ? 4 : z < 16 ? 1 : 0.25;
};
clip.notes = [{ noteId: 'q1', t: 0.27, len: 0.5, pitch: 60, vel: 100, channel: 1 }];
clip.real = false;
HX.pianoRoll.mount(makeEl('div'), track, clip);
HX.pianoRoll.state.selected.clear();
HX.pianoRoll.quantiseNotes();
out.quantisedT = clip.notes[0].t;
console.log(JSON.stringify(out));
"""
        r = _run_node(script)
        self.assertEqual(r["autoZoom48"], 0.25)
        self.assertEqual(r["pxPerBeatGetter"], 48)
        self.assertEqual(r["adaptiveZoom48"], 0.25)
        self.assertEqual(r["zoom160"], 0.125)
        self.assertEqual(r["zoom10"], 1)
        self.assertEqual(r["fixedArrange"], 0.5)
        self.assertAlmostEqual(r["quantisedT"], 0.25, places=4)


if __name__ == "__main__":
    unittest.main()
