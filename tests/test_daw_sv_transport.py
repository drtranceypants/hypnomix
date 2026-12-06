"""Session View transport parity tests (sv-transport):
- Stop All Clips is quantized and keeps the transport rolling
- Back to Arrangement lights up only when Session output differs and resumes Arrangement without stopping transport
- Launching a clip or scene while stopped starts the transport cleanly
- Double Stop returns cleanly to 1.1.1 (serialized after transport_stop)
- Recording Session clips/scenes into the Arrangement with #btnRec (including past song end)
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if res.returncode != 0:
        raise AssertionError(
            f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return json.loads(res.stdout)


HARNESS = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = %s;

class ClassList {
  constructor() { this._s = new Set(); }
  add(...cs) { cs.filter(Boolean).forEach((c) => this._s.add(c)); }
  remove(...cs) { cs.forEach((c) => this._s.delete(c)); }
  toggle(c, f) { const on = f === undefined ? !this._s.has(c) : !!f; if (on) this._s.add(c); else this._s.delete(c); return on; }
  contains(c) { return this._s.has(c); }
}
class El {
  constructor(tag, id) {
    this.tagName = String(tag || 'div').toUpperCase();
    this.attributes = {};
    this.dataset = {};
    this.style = {};
    this.classList = new ClassList();
    this.listeners = {};
    this._text = '';
    this.hidden = false;
    this.disabled = false;
    if (id) { this._id = id; this.attributes.id = id; }
  }
  get id() { return this._id || ''; }
  set id(v) { this._id = v; this.attributes.id = v; }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v == null ? '' : v); }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return this.attributes[k] !== undefined ? this.attributes[k] : null; }
  addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); }
  click() { if (typeof this.onclick === 'function') this.onclick({}); (this.listeners.click || []).forEach((fn) => fn({})); }
}

const els = {
  '#btnBackToArr': new El('button', 'btnBackToArr'),
  '#btnPlay': new El('button', 'btnPlay'),
  '#btnStop': new El('button', 'btnStop'),
  '#btnRec': new El('button', 'btnRec'),
};
const evs = {};
const calls = [];
const logs = [];
const toasts = [];
let nowMs = 1000;

const HX = {
  $: (s) => els[s] || null,
  $$: (s) => (els[s] ? [els[s]] : []),
  on: (e, fn) => ((evs[e] = evs[e] || []).push(fn)),
  emit: (e, d) => (evs[e] || []).forEach((fn) => fn(d)),
  clamp: (v, a, b) => Math.max(a, Math.min(b, v)),
  log: (k, m) => logs.push([k, m]),
  toast: (m) => toasts.push(m),
  info: () => {},
  exportBusy: () => false,
  exportRefused: () => false,
  liveEngine: { kick: () => {}, rec: async (on) => { calls.push(['transport_set_record_enable', { enabled: on }]); } },
  mcp: {
    connected: true,
    tools: ['cue_list', 'cue_launch', 'scene_launch', 'cue_stop', 'cue_set_clip', 'cue_capture_to_arrangement', 'region_resize_samples', 'transport_play', 'transport_stop', 'transport_locate_sample'],
    has: (n) => HX.mcp.tools.includes(n),
    call: async (name, args) => {
      calls.push([name, args || {}]);
      if (typeof ctx._onMcp === 'function') return ctx._onMcp(name, args || {});
      return {};
    },
    play: async () => { calls.push(['transport_play', {}]); return {}; },
    stop: async () => { calls.push(['transport_stop', {}]); return {}; },
    locate: async (sample) => { calls.push(['transport_locate_sample', { sample }]); return {}; },
    loopToggle: async (enabled) => { calls.push(['transport_loop_toggle', { enabled }]); return {}; },
    loopRange: async (a, b) => { calls.push(['transport_loop_location_samples', { a, b }]); return {}; },
  },
};

const ctx = {
  window: null,
  HX,
  els,
  calls,
  logs,
  toasts,
  performance: { now: () => nowMs },
  setNow: (v) => { nowMs = v; },
  requestAnimationFrame: () => 1,
  setTimeout: (fn) => { return 1; },
  clearTimeout: () => {},
  setInterval: () => 1,
  clearInterval: () => {},
  console, JSON, Math, Number, String, Array, Object, Boolean, Promise, Set, Map, RegExp, Date, Error, isFinite, parseFloat, parseInt,
};
ctx.window = ctx;
vm.createContext(ctx);

function loadJs(rel) {
  vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), ctx, { filename: rel });
}
loadJs('js/store.js');
HX.S.session = {
  name: 'Demo', tempo: 120, meter: [4, 4], sig: [4, 4], sampleRate: 48000, lengthBeats: 64,
  loop: { on: false, start: 0, end: 16 },
  tracks: [
    { id: 't1', name: 'Drums', kind: 'midi', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } },
    { id: 't2', name: 'Guitar', kind: 'audio', real: true, clips: [], sends: [], devices: [], meter: { l: -120, r: -120, pk: -120 } },
  ],
  returns: [],
  master: { id: 'M', name: 'Master', isMaster: true, faderDb: 0, sends: [], devices: [], clips: [], meter: { l: -120, r: -120, pk: -120 } },
};
HX.S.scenes = [
  { name: 'Scene 1', len: 8, slots: [{ name: 'Drums 1', clipId: 'c1', len: 8 }, { name: 'Gtr 1', clipId: 'c2', len: 8 }] },
  { name: 'Scene 2', len: 8, slots: [{ name: 'Drums 2', clipId: 'c3', len: 8 }, { name: 'Gtr 2', clipId: 'c4', len: 8 }] },
];
loadJs('js/transport.js');
loadJs('js/cues.js');
"""


class TestSessionTransport(unittest.TestCase):
    def test_stop_all_clips_is_quantized_and_keeps_transport_rolling(self):
        script = (HARNESS % json.dumps(str(ROOT))) + r"""
(async () => {
  HX.T.playing = true; HX.T.anchorBeat = 8; HX.T.anchorT = 1000;
  HX.cues.rolling = true;
  HX.cues.tracks = {
    t1: { playingSlot: 0, slots: { 0: { slot: 0, state: 'running', name: 'Drums 1' } } },
    t2: { playingSlot: 0, slots: { 0: { slot: 0, state: 'running', name: 'Gtr 1' } } },
  };
  await HX.stopAllClips();
  const engineRes = { calls: calls.slice(), playing: HX.T.playing };

  /* Demo mode too */
  calls.length = 0;
  HX.mcp.connected = false;
  HX.S.launched = { t1: { scene: 0, clipId: 'c1', startBeat: 8, len: 8 } };
  await HX.stopAllClips();
  const demoRes = { launched: Object.keys(HX.S.launched), playing: HX.T.playing, calls: calls.slice() };
  console.log(JSON.stringify({ engineRes, demoRes }));
})();
"""
        r = _run_node(script)
        self.assertEqual(r["engineRes"]["calls"], [["cue_stop", {"now": False}]])
        self.assertTrue(r["engineRes"]["playing"])
        self.assertEqual(r["demoRes"]["launched"], [])
        self.assertTrue(r["demoRes"]["playing"])
        self.assertEqual(r["demoRes"]["calls"], [])


if __name__ == "__main__":
    unittest.main()
