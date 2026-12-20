"""Tests for Piano Roll MPE Expression Lanes, Multi-Clip Ghost Notes,
Velocity Deviation (±velRange), and Live 12 Ornament/Span/Connect transforms
(hypnomix/app/daw/js/pr_mpe_multi.js + pianoroll.js).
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
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(20),
    )
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout.strip())


HARNESS = f"""
const fs = require('fs');
const path = require('path');

const activeElRef = {{ current: null }};
const drawCalls = [];

function makeEl(tag, attrs, ...kids) {{
  const el = {{
    tagName: (tag || 'DIV').toUpperCase(),
    attrs: Object.assign({{}}, attrs || {{}}),
    style: {{}},
    dataset: {{}},
    children: [],
    textContent: '',
    value: '',
    hidden: false,
    isConnected: true,
    clientWidth: 400,
    clientHeight: 140,
    _listeners: {{}},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    getAttribute(k) {{ return this.attrs[k]; }},
    addEventListener(ev, fn) {{ (this._listeners[ev] = this._listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{ this._listeners[ev] = (this._listeners[ev] || []).filter((f) => f !== fn); }},
    dispatchEvent(ev) {{ (this._listeners[ev.type] || []).forEach((fn) => fn(ev)); }},
    append(...cs) {{ cs.forEach((c) => this.children.push(c)); }},
    contains(other) {{ return other === this || this.children.some((c) => c && c.contains && c.contains(other)); }},
    focus() {{ activeElRef.current = this; }},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: this.clientWidth, height: this.clientHeight }}; }},
    setPointerCapture() {{}},
    getContext() {{
      const ctx = {{
        fillStyle: '', strokeStyle: '', lineWidth: 1, globalAlpha: 1, font: '',
        fillRect(x, y, w, h) {{ drawCalls.push({{ op: 'fillRect', fill: this.fillStyle, alpha: this.globalAlpha, x, y, w, h }}); }},
        strokeRect(x, y, w, h) {{ drawCalls.push({{ op: 'strokeRect', stroke: this.strokeStyle, alpha: this.globalAlpha, x, y, w, h }}); }},
        fillText() {{}}, clearRect() {{}}, setTransform() {{}},
        beginPath() {{}}, moveTo() {{}}, lineTo() {{}}, stroke() {{}},
      }};
      return ctx;
    }},
  }};
  if (attrs && attrs.onclick) el.onclick = attrs.onclick;
  kids.forEach((k) => el.children.push(k));
  return el;
}}

global.window = global;
global.performance = {{ now: () => Date.now() }};
global.requestAnimationFrame = (fn) => fn();
global.localStorage = {{ getItem: () => null, setItem() {{}} }};
global.document = {{
  get activeElement() {{ return activeElRef.current; }},
  addEventListener() {{}},
}};

const evBus = {{}};
const ops = [];
global.HX = {{
  S: {{
    session: {{
      name: 'Test', tempo: 120, sig: [4, 4], sampleRate: 48000, lengthBeats: 32,
      tracks: [{{
        id: 't1', name: 'Lead', color: '#ff8800',
        clips: [{{
          id: 'c1', kind: 'midi', real: false, start: 0, len: 4,
          notes: [
            {{ noteId: 'n1', t: 0, len: 0.5, pitch: 60, vel: 100, channel: 1 }},
            {{ noteId: 'n2', t: 1, len: 0.5, pitch: 64, vel: 90, channel: 1 }},
            {{ noteId: 'n3', t: 2, len: 0.5, pitch: 67, vel: 80, channel: 1 }},
          ],
        }}],
      }}],
      returns: [], master: null,
    }},
    ui: {{ trackId: 't1', clipId: 'c1', bottom: 'clip', zoom: 16, scrollX: 0 }},
    history: [], future: [],
  }},
  on(ev, fn) {{ (evBus[ev] = evBus[ev] || []).push(fn); }},
  emit(ev, data) {{ (evBus[ev] || []).forEach((fn) => fn(data)); }},
  onFrame() {{}},
  log() {{}},
  toast() {{}},
  css() {{ return '#222222'; }},
  fitCanvas(cv) {{ return cv.getContext('2d'); }},
  findClip(id) {{
    for (const t of HX.S.session.tracks) {{
      for (const c of t.clips) {{
        if (c.id === id) return {{ track: t, clip: c }};
      }}
    }}
    return null;
  }},
  h(sel, attrs, ...kids) {{
    const tag = String(sel || 'div').split('.')[0] || 'div';
    return makeEl(tag, attrs, ...kids);
  }},
  commit(label, opList) {{
    (opList || []).forEach((op) => {{
      ops.push(Object.assign({{ label }}, op));
      const handler = HX.opHandlers && HX.opHandlers[op.param];
      if (handler && handler.apply) handler.apply(op, op.after);
    }});
    return Promise.resolve(opList);
  }},
  opHandlers: {{}},
}};

const dawJs = {json.dumps(str(ROOT / "js"))};
eval(fs.readFileSync(path.join(dawJs, 'pr_mpe_multi.js'), 'utf8'));
eval(fs.readFileSync(path.join(dawJs, 'pianoroll.js'), 'utf8'));
"""


class TestPianoRollMpeMulti(unittest.TestCase):
    def test_script_order_in_index_html(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        i_mpe = html.index('src="js/pr_mpe_multi.js"')
        i_pr = html.index('src="js/pianoroll.js"')
        self.assertLess(i_mpe, i_pr, "pr_mpe_multi.js must load before pianoroll.js")

    def test_mpe_expression_lanes_breakpoints_and_tabs(self):
        out = _run_node(HARNESS + """
const container = makeEl('div');
const pair = HX.findClip('c1');
HX.pianoRoll.mount(container, pair.track, pair.clip);
const n1 = pair.clip.notes[0];
const M = HX.prMpeMulti;
M.setLanePoint(n1, 'bend', 0.0, 0);
M.setLanePoint(n1, 'bend', 0.5, 12);
M.setLanePoint(n1, 'bend', 1.0, 24);
M.setLanePoint(n1, 'slide', 0.25, 96);
M.setLanePoint(n1, 'pressure', 0.5, 110);
const midBend = M.sampleLane(n1, 'bend', 0.25);
const clampedBend = M.setLanePoint(n1, 'bend', 0.8, 999);
HX.pianoRoll.setExpressionLane('slide');
const activeLane = HX.pianoRoll.getExpressionLane();
M.removeLanePoint(n1, 'bend', 1);
console.log(JSON.stringify({
  laneIds: M.LANES.map((l) => l.id),
  midBend,
  clampedV: clampedBend.v,
  bendCountAfterRemove: n1.mpe.bend.length,
  slideCount: n1.mpe.slide.length,
  pressureCount: n1.mpe.pressure.length,
  activeLane,
}));
""")
        self.assertEqual(out["laneIds"], ["velocity", "bend", "slide", "pressure"])
        self.assertAlmostEqual(out["midBend"], 6.0, places=4)
        self.assertEqual(out["clampedV"], 48)
        self.assertEqual(out["bendCountAfterRemove"], 3)
        self.assertEqual(out["slideCount"], 1)
        self.assertEqual(out["pressureCount"], 1)
        self.assertEqual(out["activeLane"], "slide")

    def test_multiclip_ghost_notes_render_translucent(self):
        out = _run_node(HARNESS + """
const container = makeEl('div');
const pair = HX.findClip('c1');
HX.pianoRoll.mount(container, pair.track, pair.clip);
drawCalls.length = 0;
const ghosts = HX.pianoRoll.setGhostClips([
  { clipId: 'c1', color: '#ff8800', start: 0, notes: [{ t: 0, len: 1, pitch: 60, vel: 100 }] },
  { clipId: 'c2', trackId: 't2', color: '#33ccaa', start: 0, notes: [{ t: 0.5, len: 1, pitch: 62, vel: 90 }] },
]);
const ghostRects = drawCalls.filter((d) => d.op === 'fillRect' && d.fill === '#33ccaa' && d.alpha < 0.5);
console.log(JSON.stringify({
  ghostCount: ghosts.length,
  ghostClipIds: ghosts.map((g) => g.clipId),
  ghostRectCount: ghostRects.length,
}));
""")
        self.assertEqual(out["ghostCount"], 1)
        self.assertEqual(out["ghostClipIds"], ["c2"])
        self.assertGreaterEqual(out["ghostRectCount"], 1)

    def test_velocity_deviation_and_resolution(self):
        out = _run_node(HARNESS + """
const container = makeEl('div');
const pair = HX.findClip('c1');
HX.pianoRoll.mount(container, pair.track, pair.clip);
ops.length = 0;
HX.pianoRoll.setVelocityDeviation(20);
const n1 = pair.clip.notes[0];
const lo = HX.prMpeMulti.resolveVelocity(n1, () => 0);
const hi = HX.prMpeMulti.resolveVelocity(n1, () => 1);
console.log(JSON.stringify({
  opCount: ops.length,
  velRange: n1.velRange,
  lo,
  hi,
}));
""")
        self.assertEqual(out["opCount"], 1)
        self.assertEqual(out["velRange"], 20)
        self.assertEqual(out["lo"], 80)
        self.assertEqual(out["hi"], 120)

    def test_ornament_span_connect_single_undo_steps(self):
        out = _run_node(HARNESS + """
const container = makeEl('div');
const pair = HX.findClip('c1');
HX.pianoRoll.mount(container, pair.track, pair.clip);

ops.length = 0;
HX.pianoRoll.applyTransform('span', { factor: 2 });
const afterSpanLens = pair.clip.notes.map((n) => n.len);
const spanOps = ops.length;

ops.length = 0;
pair.clip.notes.forEach((n) => { n.len = 0.25; });
HX.pianoRoll.applyTransform('connect', {});
const afterConnectLens = pair.clip.notes.map((n) => n.len);
const connectOps = ops.length;

ops.length = 0;
HX.pianoRoll.applyTransform('ornament', { offsetBeats: 0.0625, pitchOffset: -1, velScale: 0.5 });
const afterOrnamentCount = pair.clip.notes.length;
const ornamentOps = ops.length;
const ornamentOpType = ops[0] && ops[0].param;

console.log(JSON.stringify({
  spanOps,
  afterSpanLens,
  connectOps,
  afterConnectLens,
  ornamentOps,
  ornamentOpType,
  afterOrnamentCount,
}));
""")
        self.assertEqual(out["spanOps"], 1)
        self.assertEqual(out["afterSpanLens"], [1.0, 1.0, 1.0])
        self.assertEqual(out["connectOps"], 1)
        self.assertEqual(out["afterConnectLens"], [1.0, 1.0, 0.25])
        self.assertEqual(out["ornamentOps"], 1)
        self.assertEqual(out["ornamentOpType"], "midiNotesImport")
        self.assertEqual(out["afterOrnamentCount"], 6)


if __name__ == "__main__":
    unittest.main()
