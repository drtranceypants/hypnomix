"""Arrangement grid, snap and loop brace drag tests."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)


def _run_js(body: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    arrange_src = (ROOT / "js" / "arrange.js").read_text(encoding="utf-8")
    # arrange.js takes its track heights and zoom sums from trackview.js, so that is loaded first
    trackview_src = (ROOT / "js" / "trackview.js").read_text(encoding="utf-8")
    script = f"""
const listeners = {{}};
const docListeners = {{}};
function mkEl(tag) {{
  const el = {{
    tagName: (tag || 'div').toUpperCase(),
    style: {{}},
    dataset: {{}},
    attrs: {{}},
    children: [],
    classList: {{
      _s: new Set(),
      add(c) {{ this._s.add(c); }},
      remove(c) {{ this._s.delete(c); }},
      toggle(c, v) {{ if (v === undefined) {{ this._s.has(c) ? this._s.delete(c) : this._s.add(c); }} else if (v) this._s.add(c); else this._s.delete(c); }},
      contains(c) {{ return this._s.has(c); }},
    }},
    clientWidth: 800,
    clientHeight: 400,
    scrollTop: 0,
    innerHTML: '',
    textContent: '',
    _ev: {{}},
    addEventListener(t, fn, opts) {{ (this._ev[t] = this._ev[t] || []).push({{ fn, once: !!(opts && opts.once) }}); }},
    removeEventListener(t, fn) {{ this._ev[t] = (this._ev[t] || []).filter((x) => x.fn !== fn); }},
    dispatch(t, ev) {{
      const list = (this._ev[t] || []).slice();
      for (const item of list) {{
        if (item.once) this.removeEventListener(t, item.fn);
        item.fn(ev);
      }}
    }},
    setPointerCapture() {{}},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, right: 800, bottom: 52, width: 800, height: 52 }}; }},
    setAttribute(k, v) {{ this.attrs[k] = String(v); }},
    removeAttribute(k) {{ delete this.attrs[k]; }},
    toggleAttribute(k, f) {{ const on = f === undefined ? !(k in this.attrs) : !!f; if (on) this.attrs[k] = ''; else delete this.attrs[k]; return on; }},
    append(...kids) {{ this.children.push(...kids.filter(Boolean)); }},
    remove() {{}},
    focus() {{}},
    contains() {{ return false; }},
    querySelector() {{ return null; }},
    querySelectorAll() {{ return []; }},
  }};
  return el;
}}

const storage = {{}};
global.localStorage = {{
  getItem(k) {{ return Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null; }},
  setItem(k, v) {{ storage[k] = String(v); }},
}};
global.innerWidth = 1280;
global.innerHeight = 800;
global.ResizeObserver = class {{ observe() {{}} }};
const byId = {{ viewArrange: mkEl('div') }};
global.document = {{
  documentElement: {{ dataset: {{ theme: 'dark' }} }},
  activeElement: {{ tagName: 'BODY', isContentEditable: false }},
  body: mkEl('body'),
  addEventListener(t, fn) {{ (docListeners[t] = docListeners[t] || []).push(fn); }},
}};
global.window = global;

const loopCalls = [];
const toasts = [];
const HX = (global.window.HX = {{
  S: {{
    session: {{
      name: 'Demo',
      tempo: 120,
      sampleRate: 48000,
      lengthBeats: 128,
      loop: {{ on: true, start: 8, end: 24 }},
      sections: [],
      tracks: [
        {{ id: 't1', name: 'Drums', color: '#888', height: 52, kind: 'audio', clips: [{{ id: 'c1', name: 'Beat', start: 16, len: 8, kind: 'audio', peaks: [] }}], devices: [], sends: [], meter: {{}} }},
        {{ id: 't2', name: 'Lead', color: '#999', height: 52, kind: 'audio', clips: [], devices: [], sends: [], meter: {{}} }},
      ],
      returns: [{{ id: 'r1', name: 'Return A', isReturn: true, color: '#777', height: 52, clips: [], devices: [], sends: [], meter: {{}} }}],
      master: {{ id: 'm1', name: 'Master', isMaster: true, color: '#666', height: 52, clips: [], devices: [], sends: [], meter: {{}} }},
    }},
    findings: [],
    ui: {{ view: 'arrange', trackId: 't1', clipId: null, zoom: 10, scrollX: 0, grid: 'adaptive', triplet: false, snap: true }},
  }},
  T: {{ playing: false }},
  mcp: {{ connected: false }},
  peaks: {{ hold() {{}} }},
  clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
  css: () => '#888',
  $: (sel) => (sel.startsWith('#') ? byId[sel.slice(1)] || null : null),
  h(spec, attrs, ...kids) {{
    const el = mkEl(spec.split(/[.#]/)[0] || 'div');
    const idm = spec.match(/#([^.#]+)/);
    if (idm) byId[idm[1]] = el;
    if (attrs) {{
      for (const [k, v] of Object.entries(attrs)) {{
        if (k === 'style') Object.assign(el.style, v);
        else if (k.startsWith('on')) el[k] = v;
        else el.attrs[k] = v;
      }}
    }}
    el.append(...kids);
    return el;
  }},
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit(ev, data) {{ (listeners[ev] || []).forEach((fn) => fn(data)); }},
  onFrame() {{}},
  watchVisible() {{}},
  unwatchVisible() {{}},
  isTrackSelected: () => false,
  fmtDb: () => '0.0',
  fmtPan: () => 'C',
  bindDrag() {{}},
  markHeld() {{}},
  barOf: (b) => 1 + b / 4,
  allTracks() {{ return [...HX.S.session.tracks, ...HX.S.session.returns, HX.S.session.master]; }},
  track(id) {{ return HX.allTracks().find((t) => t.id === id); }},
  findClip(cid) {{
    for (const t of HX.allTracks()) {{
      const c = t.clips.find((x) => x.id === cid);
      if (c) return {{ track: t, clip: c }};
    }}
    return null;
  }},
  pos: () => 0,
  locate() {{}},
  info() {{}},
  toast(m) {{ toasts.push(m); }},
  modalOpen: () => false,
  noEngineScreen: () => false,
  setLoopRange(s, e) {{ loopCalls.push([s, e]); }},
}});

{trackview_src}

{arrange_src}

HX.mountArrange();
{body}
"""
    proc = subprocess.run([node], input=script, capture_output=True, text=True, encoding="utf-8", check=False, timeout=_timeouts.scaled(120))
    if proc.returncode != 0:
        raise AssertionError(f"node failed ({proc.returncode}):\n{proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


class GridZoomTests(unittest.TestCase):
    def test_snap_for_each_grid_setting_and_zoom_level(self):
        res = _run_js("""
const A = HX.arrange;
const out = {
  adaptive_z2: A.snap(2.3, { zoom: 2, grid: 'adaptive', triplet: false, snap: true }),
  adaptive_z10: A.snap(2.3, { zoom: 10, grid: 'adaptive', triplet: false, snap: true }),
  adaptive_z24: A.snap(2.3, { zoom: 24, grid: 'adaptive', triplet: false, snap: true }),
  bar_z24: A.snap(2.3, { zoom: 24, grid: '1bar', triplet: false, snap: true }),
  half_z24: A.snap(2.3, { zoom: 24, grid: '1/2', triplet: false, snap: true }),
  quarter_z2: A.snap(2.3, { zoom: 2, grid: '1/4', triplet: false, snap: true }),
  eighth_z2: A.snap(2.3, { zoom: 2, grid: '1/8', triplet: false, snap: true }),
  sixteenth_z2: A.snap(2.3, { zoom: 2, grid: '1/16', triplet: false, snap: true }),
  triplet_quarter: A.snap(0.7, { zoom: 10, grid: '1/4', triplet: true, snap: true }),
  triplet_eighth: A.snap(0.35, { zoom: 10, grid: '1/8', triplet: true, snap: true }),
  snap_off: A.snap(2.37, { zoom: 10, grid: '1/4', triplet: false, snap: false }),
};
console.log(JSON.stringify(out));
""")
        self.assertAlmostEqual(res["adaptive_z2"], 4.0)
        self.assertAlmostEqual(res["adaptive_z10"], 2.0)
        self.assertAlmostEqual(res["adaptive_z24"], 2.25)
        self.assertAlmostEqual(res["bar_z24"], 4.0)
        self.assertAlmostEqual(res["half_z24"], 2.0)
        self.assertAlmostEqual(res["quarter_z2"], 2.0)
        self.assertAlmostEqual(res["eighth_z2"], 2.5)
        self.assertAlmostEqual(res["sixteenth_z2"], 2.25)
        self.assertAlmostEqual(res["triplet_quarter"], 2.0 / 3.0, places=6)
        self.assertAlmostEqual(res["triplet_eighth"], 1.0 / 3.0, places=6)
        self.assertAlmostEqual(res["snap_off"], 2.37, places=6)

    def test_grid_choice_is_kept_per_session(self):
        res = _run_js("""
const A = HX.arrange;
A.setGrid('1/8');
A.toggleTriplet();
A.toggleSnap();
HX.S.session.name = 'Other';
A.loadViewState();
const other = { grid: HX.S.ui.grid, triplet: HX.S.ui.triplet, snap: HX.S.ui.snap };
HX.S.session.name = 'Demo';
A.loadViewState();
const restored = { grid: HX.S.ui.grid, triplet: HX.S.ui.triplet, snap: HX.S.ui.snap };
console.log(JSON.stringify({ other, restored }));
""")
        self.assertEqual(res["other"], {"grid": "adaptive", "triplet": False, "snap": True})
        self.assertEqual(res["restored"], {"grid": "1/8", "triplet": True, "snap": False})

    def test_loop_brace_drag_makes_one_call_on_release(self):
        res = _run_js("""
// topCv is the first child of topLeft (first child of arr-top)
const topCv = byId.viewArrange.children[0].children[0].children[0];
HX.S.ui.zoom = 10;
HX.S.ui.scrollX = 0;
HX.S.ui.grid = '1/4';
HX.S.ui.snap = true;
HX.S.session.loop = { on: true, start: 8, end: 24 };
// Loop brace sits at y = TOP_OVW(0) + TOP_SEC(18) = 18..28 by default; x = 80..240
const hitL = HX.arrange.loopHit(80, 20);
const hitR = HX.arrange.loopHit(240, 20);
const hitBody = HX.arrange.loopHit(160, 20);
// Drag body right by 40px (4 beats) across multiple pointermoves: only 1 call on release
topCv.dispatch('pointerdown', { button: 0, clientX: 160, clientY: 20, pointerId: 1 });
topCv.dispatch('pointermove', { clientX: 180, clientY: 20 });
topCv.dispatch('pointermove', { clientX: 200, clientY: 20 });
const midCount = loopCalls.length;
topCv.dispatch('pointerup', { clientX: 200, clientY: 20 });
const afterBody = { count: loopCalls.length, call: loopCalls[0], loop: Object.assign({}, HX.S.session.loop) };
// Drag right end from 280 (beat 28) to 320 (beat 32)
topCv.dispatch('pointerdown', { button: 0, clientX: 280, clientY: 20, pointerId: 2 });
topCv.dispatch('pointermove', { clientX: 300, clientY: 20 });
topCv.dispatch('pointermove', { clientX: 320, clientY: 20 });
topCv.dispatch('pointerup', { clientX: 320, clientY: 20 });
const afterEnd = { count: loopCalls.length, call: loopCalls[1], loop: Object.assign({}, HX.S.session.loop) };
const located = [];
HX.locate = (b) => located.push(b);
topCv.dispatch('pointerdown', { button: 0, clientX: 200, clientY: 20, pointerId: 3 });
topCv.dispatch('pointerup', { clientX: 200, clientY: 20 });
// a click with a pixel of hand shake is still a click
topCv.dispatch('pointerdown', { button: 0, clientX: 200, clientY: 20, pointerId: 4 });
topCv.dispatch('pointermove', { clientX: 201, clientY: 20 });
topCv.dispatch('pointerup', { clientX: 201, clientY: 20 });
const click = { count: loopCalls.length, located };
HX.setArrangeOverview(true);
const hitLWithOverview = HX.arrange.loopHit(120, 34);
HX.setArrangeOverview(false);
console.log(JSON.stringify({ hitL, hitR, hitBody, midCount, afterBody, afterEnd, click, hitLWithOverview }));
""")
        self.assertEqual(res["hitL"], "loopL")
        self.assertEqual(res["hitR"], "loopR")
        self.assertEqual(res["hitBody"], "loopBody")
        self.assertEqual(res["hitLWithOverview"], "loopL")
        self.assertEqual(res["midCount"], 0)
        self.assertEqual(res["afterBody"]["count"], 1)
        self.assertEqual(res["afterBody"]["call"], [12, 28])
        self.assertEqual(res["afterEnd"]["count"], 2)
        self.assertEqual(res["afterEnd"]["call"], [12, 32])
        # a click on the brace without a drag places the playhead and sends no loop call
        self.assertEqual(res["click"], {"count": 2, "located": [20, 20]})


class LoopRangeEngineCallTests(unittest.TestCase):
    """transport.js: moving the brace is one transport_loop_location_samples call; shift-drag also switches the loop on."""

    def test_brace_move_is_one_engine_call(self):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node is not on PATH")
        src = (ROOT / "js" / "transport.js").read_text(encoding="utf-8")
        script = """
global.window = global;
global.requestAnimationFrame = () => 0;
const calls = [];
const HX = (global.HX = {
  S: { session: { tempo: 120, sampleRate: 48000, lengthBeats: 128, loop: { on: true, start: 8, end: 24 } } },
  mcp: {
    connected: true,
    loopRange(s, e) { calls.push(['transport_loop_location_samples', s, e]); return Promise.resolve(); },
    loopToggle(on) { calls.push(['transport_loop_toggle', on]); return Promise.resolve(); },
  },
  beatsToSec: (b) => b * 0.5,
  exportBusy: () => false,
  exportRefused() {},
  on() {}, emit() {}, log() {},
});
""" + src + """
(async () => {
  HX.S.session.loop.on = false;
  HX.setLoopRange(12, 28);
  const moved = Object.assign({}, HX.S.session.loop);
  await new Promise((r) => setTimeout(r, 10));
  const brace = calls.splice(0);
  HX.setLoopRange(4, 8, true);
  const shown = Object.assign({}, HX.S.session.loop);
  await new Promise((r) => setTimeout(r, 10));
  const shift = calls.splice(0);
  HX.T.playing = true;
  HX.setLoopRange(4, 8, true);
  await new Promise((r) => setTimeout(r, 10));
  console.log(JSON.stringify({ brace, shift, moved, shown, playing: calls }));
})();
"""
        proc = subprocess.run([node], input=script, capture_output=True, text=True, encoding="utf-8", check=False, timeout=_timeouts.scaled(120))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(proc.stdout)
        self.assertEqual(res["brace"], [["transport_loop_location_samples", 288000, 672000]])
        # The page's brace and Loop button follow at once (Loop Selection said "Loop set" and showed the old loop).
        self.assertEqual(res["moved"], {"on": False, "start": 12, "end": 28})
        self.assertEqual(res["shown"], {"on": True, "start": 4, "end": 8})
        # Stopped: only the range is sent (the engine's loop switch would start playback).
        self.assertEqual(res["shift"], [["transport_loop_location_samples", 96000, 192000]])
        # Playing: the range, then the loop is switched on.
        self.assertEqual(res["playing"], [["transport_loop_location_samples", 96000, 192000], ["transport_loop_toggle", True]])


if __name__ == "__main__":
    unittest.main()
