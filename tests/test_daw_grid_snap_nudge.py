"""Arrangement Grid, Snap & Clip Nudging tests (Ableton Live 12 parity)."""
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
    value: '',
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

const commits = [];
const toasts = [];
let playhead = 18.3;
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
      ],
      returns: [{{ id: 'r1', name: 'Return A', isReturn: true, color: '#777', height: 52, clips: [], devices: [], sends: [], meter: {{}} }}],
      master: {{ id: 'm1', name: 'Master', isMaster: true, color: '#666', height: 52, clips: [], devices: [], sends: [], meter: {{}} }},
    }},
    findings: [],
    ui: {{ view: 'arrange', trackId: 't1', clipId: 'c1', zoom: 10, scrollX: 0, grid: '1/4', triplet: false, snap: true }},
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
        else if (k === 'value') el.value = String(v);
        else el.attrs[k] = v;
      }}
    }}
    for (const k of kids.flat()) {{
      if (typeof k === 'string') el.textContent += k;
      else if (k) el.children.push(k);
    }}
    return el;
  }},
  on(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
  emit(ev, a) {{ (listeners[ev] || []).forEach((fn) => fn(a)); }},
  onFrame() {{}},
  watchVisible() {{}},
  bindDrag() {{}},
  dragVal() {{}},
  isTrackSelected(id) {{ return HX.S.ui.trackId === id; }},
  markHeld() {{}},
  fmtDb(v) {{ return String(v); }},
  fmtPan(v) {{ return String(v); }},
  barOf: (b) => 1 + b / 4,
  allTracks() {{ return [...HX.S.session.tracks, ...HX.S.session.returns, HX.S.session.master]; }},
  track(id) {{ return HX.allTracks().find((t) => t.id === id) || null; }},
  findClip(id) {{
    for (const t of HX.S.session.tracks) {{
      const c = t.clips.find((x) => x.id === id);
      if (c) return {{ track: t, clip: c }};
    }}
    return null;
  }},
  select(tid, cid) {{ HX.S.ui.trackId = tid; HX.S.ui.clipId = cid || null; }},
  pos() {{ return playhead; }},
  locate(b) {{ playhead = b; }},
  bbtStr(b) {{ return String(b); }},
  modalOpen() {{ return false; }},
  toast(m) {{ toasts.push(m); }},
  info() {{}},
  setLocal(op, val) {{
    if (op.param === 'regionMove') {{
      const f = HX.findClip(op.key);
      if (f) f.clip.start = val.start;
    }}
  }},
  commit(label, ops) {{
    commits.push({{ label, ops }});
    for (const o of ops) HX.setLocal(o, o.after);
    return Promise.resolve();
  }},
}});

{trackview_src}
{arrange_src}

HX.mountArrange();

function fireKey(opts) {{
  let prevented = false, stopped = false;
  const ev = Object.assign({{
    key: '', code: '', metaKey: false, ctrlKey: false, altKey: false, shiftKey: false,
    defaultPrevented: false,
    preventDefault() {{ prevented = true; this.defaultPrevented = true; }},
    stopImmediatePropagation() {{ stopped = true; }},
  }}, opts);
  for (const fn of (docListeners.keydown || [])) {{
    fn(ev);
    if (stopped) break;
  }}
  return {{ prevented, stopped }};
}}

{body}
"""
    p = subprocess.run([node], input=script, capture_output=True, text=True, encoding="utf-8", check=False, timeout=_timeouts.scaled(120))
    if p.returncode != 0:
        raise AssertionError(f"node failed ({p.returncode}):\nSTDOUT: {p.stdout}\nSTDERR: {p.stderr}")
    return json.loads(p.stdout)


class TestArrangementGridSnapNudge(unittest.TestCase):
    def test_toolbar_controls_and_divisions(self):
        out = _run_js("""
const sel = HX.$('#gridDivSel');
const trip = HX.$('#gridTripletBtn');
const snap = HX.$('#gridSnapBtn');
const opts = sel.children.map((o) => ({ value: o.value, label: o.textContent }));
sel.onchange({ target: { value: '1/32' } });
const afterDiv = { grid: HX.S.ui.grid, step: HX.arrange.snapBeats() };
trip.onclick();
const afterTrip = { triplet: HX.S.ui.triplet, pressed: trip.attrs['aria-pressed'], step: HX.arrange.snapBeats() };
snap.onclick();
const afterSnap = { snap: HX.S.ui.snap, pressed: snap.attrs['aria-pressed'] };
console.log(JSON.stringify({ hasSel: !!sel, hasTrip: !!trip, hasSnap: !!snap, opts, afterDiv, afterTrip, afterSnap }));
""")
        self.assertTrue(out["hasSel"])
        self.assertTrue(out["hasTrip"])
        self.assertTrue(out["hasSnap"])
        labels = [o["label"] for o in out["opts"]]
        for expected in ("1 bar", "1/2", "1/4", "1/8", "1/16", "1/32"):
            self.assertIn(expected, labels)
        self.assertEqual(out["afterDiv"]["grid"], "1/32")
        self.assertAlmostEqual(out["afterDiv"]["step"], 0.125)
        self.assertTrue(out["afterTrip"]["triplet"])
        self.assertEqual(out["afterTrip"]["pressed"], "true")
        self.assertAlmostEqual(out["afterTrip"]["step"], 0.125 * 2 / 3)
        self.assertFalse(out["afterSnap"]["snap"])
        self.assertEqual(out["afterSnap"]["pressed"], "false")

    def test_snap_beat_helper_and_bypass(self):
        out = _run_js("""
HX.arrange.setGrid('1/4');
const s1 = HX.snapBeat(3.7);
HX.arrange.setGrid('1/32');
const s32 = HX.snapBeat(1.07);
const bypassMeta = HX.snapBeat(3.7, { metaKey: true });
const bypassAlt = HX.snapBeat(3.7, { altKey: true });
HX.arrange.toggleSnap();
const snapOff = HX.snapBeat(3.7);
console.log(JSON.stringify({ s1, s32, bypassMeta, bypassAlt, snapOff }));
""")
        self.assertAlmostEqual(out["s1"], 4.0)
        self.assertAlmostEqual(out["s32"], 1.125)
        self.assertAlmostEqual(out["bypassMeta"], 3.7)
        self.assertAlmostEqual(out["bypassAlt"], 3.7)
        self.assertAlmostEqual(out["snapOff"], 3.7)

    def test_split_at_playhead_uses_snap_beat(self):
        out = _run_js("""
HX.arrange.setGrid('1/4');
HX.locate(18.3);
fireKey({ key: 'e', metaKey: true });
const snappedSplit = commits[commits.length - 1].ops[0].after;
HX.arrange.toggleSnap();
HX.locate(18.3);
fireKey({ key: 'e', metaKey: true });
const freeSplit = commits[commits.length - 1].ops[0].after;
console.log(JSON.stringify({ snappedSplit, freeSplit }));
""")
        self.assertAlmostEqual(out["snappedSplit"], 18.0)
        self.assertAlmostEqual(out["freeSplit"], 18.3)

    def test_clip_nudging_grid_snap_off_and_fine(self):
        out = _run_js("""
HX.arrange.setGrid('1/8'); // 0.5 beat
const r1 = fireKey({ key: 'ArrowRight' });
const afterRight = HX.findClip('c1').clip.start;
const c1 = commits[commits.length - 1];

const r2 = fireKey({ key: 'ArrowLeft' });
const afterLeft = HX.findClip('c1').clip.start;

HX.arrange.toggleSnap(); // snap off -> 1/16 beat = 0.0625
fireKey({ key: 'ArrowRight' });
const afterSnapOff = HX.findClip('c1').clip.start;

fireKey({ key: 'ArrowRight', altKey: true }); // fine nudge 0.05 beat
const afterFine = HX.findClip('c1').clip.start;

// Clamp at 0
HX.findClip('c1').clip.start = 0.02;
fireKey({ key: 'ArrowLeft', altKey: true });
const afterClamp = HX.findClip('c1').clip.start;
const countAtZero = commits.length;
fireKey({ key: 'ArrowLeft', altKey: true }); // no-op at 0
const countAfterNoop = commits.length;

// No clip selected -> does not intercept
HX.select('t1', null);
const noClip = fireKey({ key: 'ArrowRight' });

console.log(JSON.stringify({
  r1, afterRight, c1, afterLeft, afterSnapOff, afterFine,
  afterClamp, countAtZero, countAfterNoop, noClip,
}));
""")
        self.assertTrue(out["r1"]["prevented"])
        self.assertTrue(out["r1"]["stopped"])
        self.assertAlmostEqual(out["afterRight"], 16.5)
        self.assertEqual(len(out["c1"]["ops"]), 1)
        self.assertEqual(out["c1"]["ops"][0]["param"], "regionMove")
        self.assertAlmostEqual(out["c1"]["ops"][0]["before"]["start"], 16.0)
        self.assertAlmostEqual(out["c1"]["ops"][0]["after"]["start"], 16.5)
        self.assertAlmostEqual(out["afterLeft"], 16.0)
        self.assertAlmostEqual(out["afterSnapOff"], 16.0625)
        self.assertAlmostEqual(out["afterFine"], 16.1125)
        self.assertAlmostEqual(out["afterClamp"], 0.0)
        self.assertEqual(out["countAtZero"], out["countAfterNoop"])
        self.assertFalse(out["noClip"]["prevented"])


if __name__ == "__main__":
    unittest.main()
