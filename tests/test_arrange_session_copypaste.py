"""Two-way Copy / Cut / Paste between Arrangement view and Session view (and within Session view)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js"


def run_node(case, script_body):
    node = shutil.which("node")
    if not node:
        case.skipTest("node not on PATH")
    proc = subprocess.run(
        [node, "-e", script_body, str(JS / "regions.js"), str(JS / "clips.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(25),
    )
    case.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
    return json.loads(proc.stdout.strip().splitlines()[-1])


HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const regionsPath = process.argv[1];
const clipsPath = process.argv[2];

function makeEnv(opts) {
  const o = opts || {};
  const engine = !!o.engine;
  class El {
    constructor(tag) {
      this.tagName = String(tag || 'div').toUpperCase();
      this.children = []; this.parentNode = null; this.dataset = {};
      this.style = { setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; }, getPropertyValue(k) { return this[k] || ''; } };
      this.attrs = {}; this.listeners = {}; this.hidden = false; this.value = ''; this.tabIndex = -1; this._text = '';
      const cls = new Set(); this._cls = cls;
      this.classList = {
        add: (...a) => a.forEach((c) => c && cls.add(c)),
        remove: (...a) => a.forEach((c) => cls.delete(c)),
        toggle: (c, on) => (on === undefined ? (cls.has(c) ? (cls.delete(c), false) : (cls.add(c), true)) : (on ? (cls.add(c), true) : (cls.delete(c), false))),
        contains: (c) => cls.has(c),
      };
    }
    get textContent() { return this._text; }
    set textContent(v) { this._text = String(v); }
    get innerHTML() { return ''; }
    set innerHTML(v) { this.children = []; this._text = ''; }
    remove() { if (this.parentNode) { const i = this.parentNode.children.indexOf(this); if (i >= 0) this.parentNode.children.splice(i, 1); this.parentNode = null; } }
    append(...ns) { for (const n of ns) { if (n == null || n === false) continue; if (Array.isArray(n)) { this.append(...n); continue; } if (typeof n === 'string' || typeof n === 'number') { this._text += String(n); continue; } if (n.parentNode) n.remove(); n.parentNode = this; this.children.push(n); } }
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'id') this.id = String(v); if (k === 'tabindex') this.tabIndex = +v; }
    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; }
    addEventListener(ev, fn) { (this.listeners[ev] || (this.listeners[ev] = [])).push(fn); }
    querySelectorAll() { return []; }
    querySelector() { return null; }
    focus() {}
    contains() { return false; }
    closest() { return null; }
  }
  const viewSession = new El('section'); viewSession.id = 'viewSession';
  const devices = new El('section'); devices.id = 'devices';
  const devChain = new El('div'); devChain.classList.add('dev-chain'); devices.append(devChain);
  const document = {
    activeElement: null,
    body: new El('body'),
    createElement: (t) => new El(t),
    createDocumentFragment: () => new El('frag'),
    getElementById: (id) => (id === 'viewSession' ? viewSession : id === 'devices' ? devices : null),
    querySelector: (s) => (s === '#viewSession' ? viewSession : s === '#devices' ? devices : s === '.dev-chain' ? devChain : null),
    querySelectorAll: () => [],
    addEventListener: () => {},
  };

  const t1 = { id: 't1', name: 'Drums', kind: 'audio', color: '#e67e22', real: engine, clips: [
    { id: 'r1a', name: 'Kick A', kind: 'audio', real: engine, start: 4, len: 4, offs: 0, gain: 0, muted: false },
    { id: 'r1b', name: 'Kick B', kind: 'audio', real: engine, start: 8, len: 4, offs: 0, gain: 0, muted: false },
  ] };
  const t2 = { id: 't2', name: 'Bass', kind: 'audio', color: '#3b82f6', real: engine, clips: [
    { id: 'r2', name: 'Bassline', kind: 'audio', real: engine, start: 4, len: 8, offs: 0, gain: 0, muted: false },
  ] };
  const t3 = { id: 't3', name: 'Keys', kind: 'midi', color: '#22c55e', real: engine, clips: [
    { id: 'm3', name: 'Pad Long', kind: 'midi', real: engine, start: 0, len: 16, offs: 0, gain: 0, muted: false,
      notes: [{ p: 60, t: 1, d: 2, v: 100 }, { p: 64, t: 5, d: 2, v: 90 }, { p: 67, t: 10, d: 3, v: 80 }] },
  ] };
  const tracks = [t1, t2, t3];
  const cueTracks = { t1: { slots: {} }, t2: { slots: {} }, t3: { slots: {} } };
  const mcpCalls = [];
  const toasts = [];
  const commits = [];
  const listeners = {};
  let consSeq = 1;
  let cueSeq = 1;
  let capSeq = 1;

  const S = {
    session: { name: 'TestSess', path: '/tmp/test.ardour', tempo: 120, sampleRate: 48000, tracks, returns: [], master: null, sections: [] },
    scenes: [
      { name: 'Scene 1', len: 16, slots: [null, null, null] },
      { name: 'Scene 2', len: 16, slots: [null, null, null] },
      { name: 'Scene 3', len: 16, slots: [null, null, null] },
    ],
    ui: { view: 'arrange', trackId: 't1', clipId: null, clipIds: [], timeSel: null, insertBeat: 16 },
    transport: { pos: 16, playing: false },
    launched: {},
    clipboard: null,
    history: [],
    future: [],
    log: [],
    sceneBeats: {},
  };

  const HX = {
    S,
    PEAK_RES: 48,
    arrange: { dirty: false },
    h(spec, attrs, ...children) {
      const parts = String(spec || 'div').split('.');
      const el = new El(parts[0] || 'div');
      parts.slice(1).forEach((c) => el.classList.add(c));
      if (attrs) {
        for (const [k, v] of Object.entries(attrs)) {
          if (k === 'style' && v && typeof v === 'object') Object.assign(el.style, v);
          else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
          else if (v !== undefined && v !== null && v !== false) el.setAttribute(k, v);
        }
      }
      el.append(...children);
      return el;
    },
    el: (s) => document.querySelector(s),
    clamp: (v, a, b) => (v < a ? a : v > b ? b : v),
    hash: () => 1,
    allTracks: () => tracks,
    track: (id) => tracks.find((t) => t.id === id) || null,
    findClip: (id) => {
      for (const t of tracks) {
        const c = (t.clips || []).find((x) => x.id === id);
        if (c) return { track: t, clip: c };
      }
      return null;
    },
    selectedClipIds: () => (S.ui.clipIds && S.ui.clipIds.length ? S.ui.clipIds.slice() : (S.ui.clipId ? [S.ui.clipId] : [])),
    setSelectedClips: (ids) => { S.ui.clipIds = (ids || []).slice(); S.ui.clipId = S.ui.clipIds[0] || null; },
    pos: () => S.transport.pos,
    bbtStr: (b) => 'bar ' + (Math.floor(b / 4) + 1),
    editBlocked: () => '',
    toast: (m) => toasts.push(String(m)),
    log: () => {},
    emit: (ev, d) => { (listeners[ev] || []).forEach((fn) => fn(d)); },
    on: (ev, fn) => { (listeners[ev] || (listeners[ev] = [])).push(fn); },
    onFrame: () => {},
    dbStr: (v) => String(v || 0) + ' dB',
    panStr: () => 'C',
    knob: () => new El('div'),
    fmtTime: () => '0:00',
    select: (tid, cid) => { if (tid) S.ui.trackId = tid; if (cid !== undefined) S.ui.clipId = cid; },
    modalOpen: () => false,
    stopTrackClip: () => {},
    launch: () => {},
    launchScene: () => {},
    cues: {
      available: () => engine,
      columns: () => tracks,
      tracks: cueTracks,
      rows: 8,
      slot: (tid, row) => (cueTracks[tid] && cueTracks[tid].slots && cueTracks[tid].slots[row]) || null,
      kick: () => {},
    },
    cueSetClip: async (tid, slot, src) => {
      mcpCalls.push({ tool: 'cue_set_clip', args: Object.assign({ track_id: tid, slot }, src) });
      cueTracks[tid] = cueTracks[tid] || { slots: {} };
      if (src && src.clear) {
        delete cueTracks[tid].slots[slot];
        return { ok: true, empty: true };
      }
      const rid = 'trig_' + (cueSeq++);
      const nm = (src && src.props && src.props.name) || (src && src.regionId) || 'clip';
      const beats = (src && src.props && src.props.beats) || 4;
      const obj = { slot, empty: false, regionId: rid, name: nm, beats, state: 'stopped', queued: false, quantize: (src && src.props && src.props.quantize) || 'bar' };
      cueTracks[tid].slots[slot] = obj;
      return obj;
    },
    mcp: {
      connected: engine,
      tools: engine ? ['region_consolidate', 'session_undo', 'cue_set_clip', 'cue_set_props', 'cue_stop', 'cue_capture_to_arrangement', 'region_copy_to_sample', 'cue_list'] : [],
      has: (name) => engine && ['region_consolidate', 'session_undo', 'cue_set_clip', 'cue_set_props', 'cue_stop', 'cue_capture_to_arrangement', 'region_copy_to_sample', 'cue_list'].includes(name),
      call: async (tool, args) => {
        mcpCalls.push({ tool, args });
        if (tool === 'region_consolidate') {
          if (o.failConsolidateTrack === args.track_id) throw new Error('Cannot consolidate a range containing a locked region.');
          return { ok: true, regionId: 'cons_' + (consSeq++), mode: args.mode };
        }
        if (tool === 'session_undo') return { ok: true };
        if (tool === 'cue_capture_to_arrangement') return { ok: true, regionId: 'cap_' + (capSeq++) };
        if (tool === 'region_copy_to_sample') return { ok: true, regionId: 'rcopy_' + (capSeq++) };
        if (tool === 'cue_list') {
          const outTracks = tracks.map((t) => ({
            trackId: t.id, name: t.name,
            slots: Object.values((cueTracks[t.id] && cueTracks[t.id].slots) || {}),
          }));
          return { scenes: 16, tracks: outTracks };
        }
        return { ok: true };
      },
    },
    commit: async (label, ops) => {
      commits.push({ label, ops });
      for (const op of ops) {
        const h = HX.opHandlers && HX.opHandlers[op.param];
        if (h && h.apply) h.apply(op, op.after);
        if (HX.isRegionOp && HX.isRegionOp(op) && HX.sendRegionOp) {
          await HX.sendRegionOp(op, op.after);
        }
      }
    },
  };

  const sandbox = {
    window: null, globalThis: null, HX, document,
    localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
    performance: { now: () => Date.now() },
    setTimeout, clearTimeout, setInterval: () => 0, clearInterval: () => {},
    Promise, Map, Set, Array, Object, Number, String, Math, JSON, Date, RegExp, Error, console,
    Float32Array,
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(regionsPath, 'utf8'), sandbox, { filename: 'regions.js' });
  vm.runInContext(fs.readFileSync(clipsPath, 'utf8'), sandbox, { filename: 'clips.js' });
  HX.emit('session');
  return { HX, S, tracks, cueTracks, mcpCalls, toasts, commits };
}
"""


class ArrangeSessionCopyPasteTest(unittest.TestCase):
    def test_click_drag_range_merges_per_track_into_session_engine_mode(self):
        body = HARNESS + r"""
(async () => {
  const env = makeEnv({ engine: true });
  const { HX, S, cueTracks, mcpCalls } = env;
  // Click-drag time selection [4, 12] across all 3 tracks:
  // t1 has TWO clips [4..8] & [8..12] -> must consolidate + cue_set_clip + session_undo
  // t2 has ONE exact clip [4..12] -> fast path cue_set_clip directly (NO consolidate!)
  // t3 has a partial slice of [0..16] -> must consolidate + cue_set_clip + session_undo
  S.ui.view = 'arrange';
  S.ui.timeSel = { start: 4, end: 12, trackIds: ['t1', 't2', 't3'] };
  const copied = HX.copyClip();
  S.ui.view = 'session';
  const pasted = await HX.pasteToSession('t1', 1); // paste into Scene 2 (row 1)

  const consTracks = mcpCalls.filter((c) => c.tool === 'region_consolidate').map((c) => c.args.track_id);
  const undoCount = mcpCalls.filter((c) => c.tool === 'session_undo').length;
  const setCalls = mcpCalls.filter((c) => c.tool === 'cue_set_clip' && !c.args.clear);
  const slot1Ids = {
    t1: cueTracks.t1.slots[1] && cueTracks.t1.slots[1].regionId,
    t2: cueTracks.t2.slots[1] && cueTracks.t2.slots[1].regionId,
    t3: cueTracks.t3.slots[1] && cueTracks.t3.slots[1].regionId,
  };
  const slot1Beats = {
    t1: cueTracks.t1.slots[1] && cueTracks.t1.slots[1].beats,
    t2: cueTracks.t2.slots[1] && cueTracks.t2.slots[1].beats,
    t3: cueTracks.t3.slots[1] && cueTracks.t3.slots[1].beats,
  };

  // Verify Undo clears Scene 2, and Redo puts clips back
  const hist = S.history[S.history.length - 1];
  await hist.undo();
  const afterUndo = { t1: !!cueTracks.t1.slots[1], t2: !!cueTracks.t2.slots[1], t3: !!cueTracks.t3.slots[1] };
  await hist.redo();
  const afterRedo = { t1: !!cueTracks.t1.slots[1], t2: !!cueTracks.t2.slots[1], t3: !!cueTracks.t3.slots[1] };

  console.log(JSON.stringify({
    copied, pasted,
    fromTimeSel: S.clipboard.fromTimeSel,
    rangeLen: S.clipboard.rangeLen,
    consTracks, undoCount,
    setTargets: setCalls.map((c) => ({ tid: c.args.track_id, slot: c.args.slot, rid: c.args.regionId })),
    slot1Ids, slot1Beats, afterUndo, afterRedo,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = run_node(self, body)
        self.assertTrue(res["copied"])
        self.assertTrue(res["pasted"])
        self.assertTrue(res["fromTimeSel"])
        self.assertEqual(res["rangeLen"], 8)
        # t1 (2 clips) and t3 (partial slice) consolidated; t2 (exact full clip) used fast path directly!
        self.assertEqual(res["consTracks"], ["t1", "t3"])
        self.assertEqual(res["undoCount"], 2)
        self.assertEqual(len(res["setTargets"]), 3)
        self.assertEqual([t["slot"] for t in res["setTargets"]], [1, 1, 1])
        self.assertEqual(res["setTargets"][1]["rid"], "r2")
        self.assertTrue(all(res["slot1Ids"].values()))
        self.assertEqual(res["slot1Beats"], {"t1": 8, "t2": 8, "t3": 8})
        self.assertEqual(res["afterUndo"], {"t1": False, "t2": False, "t3": False})
        self.assertEqual(res["afterRedo"], {"t1": True, "t2": True, "t3": True})

    def test_click_drag_range_merges_per_track_demo_mode(self):
        body = HARNESS + r"""
(async () => {
  const env = makeEnv({ engine: false });
  const { HX, S } = env;
  S.ui.view = 'arrange';
  S.ui.timeSel = { start: 4, end: 12, trackIds: ['t1', 't2', 't3'] };
  HX.copyClip();
  S.ui.view = 'session';
  const pasted = await HX.pasteToSession('t1', 1);
  const row1 = S.scenes[1].slots.map((s) => s && { name: s.name, len: s.len, notes: s.clip && s.clip.notes });
  // Undo / redo
  const hist = S.history[S.history.length - 1];
  await hist.undo();
  const afterUndo = S.scenes[1].slots.map(Boolean);
  await hist.redo();
  const afterRedo = S.scenes[1].slots.map(Boolean);
  console.log(JSON.stringify({ pasted, row1, afterUndo, afterRedo }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = run_node(self, body)
        self.assertTrue(res["pasted"])
        self.assertEqual(res["row1"][0]["len"], 8)
        self.assertEqual(res["row1"][1]["len"], 8)
        self.assertEqual(res["row1"][2]["len"], 8)
        # MIDI notes originally at t=1 (outside), t=5 (becomes t=1), t=10 (becomes t=6, d=2 clamped to len 8)
        midi_notes = res["row1"][2]["notes"]
        self.assertEqual(len(midi_notes), 2)
        self.assertAlmostEqual(midi_notes[0]["t"], 1.0)
        self.assertAlmostEqual(midi_notes[1]["t"], 6.0)
        self.assertAlmostEqual(midi_notes[1]["d"], 2.0)
        self.assertEqual(res["afterUndo"], [False, False, False])
        self.assertEqual(res["afterRedo"], [True, True, True])

    def test_multi_clip_selection_without_time_range_stacks_per_track_and_single_track_targets_selected(self):
        body = HARNESS + r"""
(async () => {
  const env = makeEnv({ engine: true });
  const { HX, S, cueTracks, mcpCalls } = env;
  S.ui.view = 'arrange';
  S.ui.timeSel = null;
  HX.setSelectedClips(['r1a', 'r1b', 'r2']);
  HX.copyClip();
  S.ui.view = 'session';
  await HX.pasteToSession('t1', 0);
  const multiSlots = {
    t1_0: cueTracks.t1.slots[0] && cueTracks.t1.slots[0].name,
    t1_1: cueTracks.t1.slots[1] && cueTracks.t1.slots[1].name,
    t2_0: cueTracks.t2.slots[0] && cueTracks.t2.slots[0].name,
    consCalls: mcpCalls.filter((c) => c.tool === 'region_consolidate').length,
  };

  // Single-track copy from t1 -> paste onto compatible audio track t2 at Scene 3 (row 2)
  S.ui.view = 'arrange';
  HX.setSelectedClips(['r1a']);
  HX.copyClip();
  S.ui.view = 'session';
  await HX.pasteToSession('t2', 2);
  const singleTarget = cueTracks.t2.slots[2] && cueTracks.t2.slots[2].name;

  console.log(JSON.stringify({ multiSlots, singleTarget }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = run_node(self, body)
        self.assertEqual(res["multiSlots"], {"t1_0": "Kick A", "t1_1": "Kick B", "t2_0": "Bassline", "consCalls": 0})
        self.assertEqual(res["singleTarget"], "Kick A")

    def test_session_copy_cut_paste_within_session_and_back_to_arrangement(self):
        body = HARNESS + r"""
(async () => {
  const env = makeEnv({ engine: true });
  const { HX, S, cueTracks, tracks, mcpCalls } = env;
  // Seed two slots in Session Scene 1
  await HX.cueSetClip('t1', 0, { regionId: 'r1a', props: { name: 'Kick A', beats: 4 } });
  await HX.cueSetClip('t2', 0, { regionId: 'r2', props: { name: 'Bassline', beats: 8 } });
  mcpCalls.length = 0;

  // Session -> Session copy & paste (single slot to another track/scene)
  const c1 = await HX.copySessionSlots('t1', 0);
  const p1 = await HX.pasteToSession('t2', 2);
  const sesToSesName = cueTracks.t2.slots[2] && cueTracks.t2.slots[2].name;

  // Session -> Arrangement paste (copied slot uses cue_capture_to_arrangement)
  S.ui.view = 'arrange';
  S.ui.trackId = 't1';
  S.ui.insertBeat = 24;
  const pArr = HX.pasteClip('t1', 24);
  // Wait microtasks for async commit
  await new Promise((r) => setTimeout(r, 20));
  const captureCalls = mcpCalls.filter((c) => c.tool === 'cue_capture_to_arrangement');
  const t1ClipsAfterCapture = tracks[0].clips.map((c) => ({ name: c.name, start: c.start, len: c.len }));

  // Session Cut -> Arrangement paste (slot cleared, falls back to region_copy_to_sample)
  mcpCalls.length = 0;
  S.ui.view = 'session';
  const cutOk = await HX.cutSessionSlots('t2', 0);
  const t2Slot0Cleared = !cueTracks.t2.slots[0];
  S.ui.view = 'arrange';
  HX.pasteClip('t2', 32);
  await new Promise((r) => setTimeout(r, 20));
  const copyFallbackCalls = mcpCalls.filter((c) => c.tool === 'region_copy_to_sample');

  console.log(JSON.stringify({
    c1, p1, sesToSesName, pArr,
    captureCount: captureCalls.length,
    captureArgs: captureCalls[0] && captureCalls[0].args,
    t1ClipsAfterCapture,
    cutOk, t2Slot0Cleared,
    copyFallbackCount: copyFallbackCalls.length,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = run_node(self, body)
        self.assertTrue(res["c1"])
        self.assertTrue(res["p1"])
        self.assertEqual(res["sesToSesName"], "Kick A")
        self.assertTrue(res["pArr"])
        self.assertEqual(res["captureCount"], 1)
        self.assertEqual(res["captureArgs"]["track_id"], "t1")
        self.assertEqual(res["captureArgs"]["slot"], 0)
        self.assertEqual(res["captureArgs"]["target_track_id"], "t1")
        self.assertEqual(res["captureArgs"]["at_sample"], 24 * 24000)
        self.assertTrue(any(c["start"] == 24 and c["name"] == "Kick A" for c in res["t1ClipsAfterCapture"]))
        self.assertTrue(res["cutOk"])
        self.assertTrue(res["t2Slot0Cleared"])
        self.assertEqual(res["copyFallbackCount"], 1)

    def test_consolidate_failure_falls_back_gracefully_without_orphaned_undo(self):
        body = HARNESS + r"""
(async () => {
  const env = makeEnv({ engine: true, failConsolidateTrack: 't1' });
  const { HX, S, cueTracks, mcpCalls, toasts } = env;
  S.ui.view = 'arrange';
  S.ui.timeSel = { start: 4, end: 12, trackIds: ['t1'] };
  HX.copyClip();
  S.ui.view = 'session';
  const ok = await HX.pasteToSession('t1', 0);
  console.log(JSON.stringify({
    ok,
    slotFilled: !!cueTracks.t1.slots[0],
    undoCount: mcpCalls.filter((c) => c.tool === 'session_undo').length,
    lastToast: toasts[toasts.length - 1] || '',
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = run_node(self, body)
        self.assertTrue(res["ok"])
        self.assertTrue(res["slotFilled"])
        # Consolidate threw before mutating Arrangement, so session_undo must NOT be called
        self.assertEqual(res["undoCount"], 0)
        self.assertIn("used full region", res["lastToast"])

    def test_keyboard_routing_and_wiki_documented(self):
        arr = (JS / "arrange.js").read_text(encoding="utf-8")
        self.assertIn("HX.copySessionSlots", arr)
        self.assertIn("HX.cutSessionSlots", arr)
        self.assertIn("HX.pasteToSession", arr)
        wiki = (ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        self.assertIn("click-drag time selection across one or more tracks", wiki)


if __name__ == "__main__":
    unittest.main()
