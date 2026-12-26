"""Batch 3 Group 2 regression tests:
SM-01, SM-09, ARR-01..ARR-09, MIX-10, and BUG-WIN-04.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
JS = DAW / "js"


def run_node(case, script):
    from tests import _jscheck
    cmd = _jscheck.need_runner(case)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "test_batch3.js"
        p.write_text(script, encoding="utf-8")
        r = subprocess.run(cmd + [str(p)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


COMMON_SHIM = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const ROOT = __ROOT__;
function makeEl(tag, cls) {
  const el = {
    nodeType: 1,
    tagName: (tag || 'div').toUpperCase(),
    cls: cls || [],
    kids: [],
    attrs: {},
    style: { setProperty(k, v) { el.style[k] = v; } },
    clientWidth: 800,
    clientHeight: 300,
    scrollWidth: 800,
    scrollLeft: 0,
    dataset: {},
    listeners: {},
    hidden: false,
    disabled: false,
    value: '',
    textContent: '',
    get innerHTML() { return ''; },
    set innerHTML(v) { if (!v) el.kids = []; },
    insertBefore(n, ref) { const i = el.kids.indexOf(ref); if (i >= 0) el.kids.splice(i, 0, n); else el.kids.push(n); return n; },
    get firstChild() { return el.kids[0] || null; },
    get className() { return el.cls.join(' '); },
    set className(v) { el.cls = String(v || '').trim().split(/\s+/).filter(Boolean); },
    classList: {
      add() { for (const c of arguments) if (!el.cls.includes(c)) el.cls.push(c); },
      remove() { for (const c of arguments) el.cls = el.cls.filter((x) => x !== c); },
      contains(c) { return el.cls.includes(c); },
      toggle(c, on) { const f = on === undefined ? !el.cls.includes(c) : !!on; if (f) this.add(c); else this.remove(c); },
    },
    addEventListener(ev, fn) { (el.listeners[ev] = el.listeners[ev] || []).push(fn); },
    removeEventListener(ev, fn) { if (el.listeners[ev]) el.listeners[ev] = el.listeners[ev].filter((x) => x !== fn); },
    append() { for (const k of arguments) if (k != null) { if (typeof k === 'string') el.textContent += k; else el.kids.push(k); } },
    appendChild(k) { el.kids.push(k); return k; },
    remove() {},
    setAttribute(k, v) { el.attrs[k] = String(v); },
    getAttribute(k) { return el.attrs[k] != null ? el.attrs[k] : null; },
    removeAttribute(k) { delete el.attrs[k]; },
    toggleAttribute(k, on) { const f = on === undefined ? !(k in el.attrs) : !!on; if (f) el.attrs[k] = ''; else delete el.attrs[k]; return f; },
    closest() { return null; },
    focus() {},
    querySelector(sel) { return el.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const multiCls = sel.startsWith('.') && !sel.includes(' ') ? sel.slice(1).split('.') : null;
      const wantId = sel.startsWith('#') ? sel.slice(1) : null;
      const attrMatch = /^\[([A-Za-z0-9_-]+)=["']([^"']*)["']\]$/.exec(sel);
      const walk = (n) => {
        if (!n || typeof n !== 'object') return;
        if (multiCls && n.cls && multiCls.every((c) => n.cls.includes(c))) out.push(n);
        if (wantId && (n.id === wantId || (n.attrs && n.attrs.id === wantId))) out.push(n);
        if (attrMatch && n.attrs && n.attrs[attrMatch[1]] === attrMatch[2]) out.push(n);
        if (!multiCls && !wantId && !attrMatch && n.tagName && n.tagName.toLowerCase() === sel.toLowerCase()) out.push(n);
        (n.kids || []).forEach(walk);
      };
      (el.kids || []).forEach(walk);
      return out;
    },
    click() {
      if (typeof el.onclick === 'function') el.onclick({ preventDefault() {}, stopPropagation() {} });
      (el.listeners.click || []).forEach((fn) => fn({ preventDefault() {}, stopPropagation() {} }));
    },
  };
  return el;
}
const storeStorage = new Map();
global.localStorage = {
  getItem(k) { return storeStorage.has(k) ? storeStorage.get(k) : null; },
  setItem(k, v) { storeStorage.set(k, String(v)); },
  removeItem(k) { storeStorage.delete(k); },
};
global.window = global;
global.innerWidth = 1280;
global.innerHeight = 800;
global.HX = {
  mcp: { connected: false, tools: [], has(n) { return this.tools.includes(n); }, async call() { return {}; } },
  onFrame() {},
  pos() { return 0; },
  playing() { return false; },
};
global.location = { search: '' };
global.navigator = { platform: 'MacIntel', userAgent: 'node' };
global.requestAnimationFrame = (fn) => setTimeout(fn, 0);
global.cancelAnimationFrame = (id) => clearTimeout(id);
global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
global.getComputedStyle = () => ({ getPropertyValue: () => '' });
global.performance = { now: () => Date.now() };
global.document = {
  body: makeEl('body', []),
  documentElement: makeEl('html', []),
  createElement(tag) {
    const el = makeEl(tag, []);
    el.getBoundingClientRect = () => ({ left: 0, top: 0, width: 800, height: 300, right: 800, bottom: 300 });
    el.getContext = () => ({ save() {}, restore() {}, clearRect() {}, fillRect() {}, strokeRect() {}, beginPath() {}, closePath() {}, moveTo() {}, lineTo() {}, bezierCurveTo() {}, arc() {}, stroke() {}, fill() {}, clip() {}, setLineDash() {}, measureText(s) { return { width: String(s || '').length * 6 }; }, fillText() {}, scale() {}, translate() {} });
    el.select = () => {};
    el.contains = () => false;
    el.setPointerCapture = () => {};
    return el;
  },
  createTextNode(t) { return { text: String(t) }; },
  getElementById(id) { return global.document.body.querySelector('#' + id); },
  querySelector(sel) { return global.document.body.querySelector(sel); },
  querySelectorAll(sel) { return global.document.body.querySelectorAll(sel); },
  addEventListener() {},
  removeEventListener() {},
};
function loadScript(rel) {
  const code = fs.readFileSync(path.join(ROOT, 'hypnomix', 'app', 'daw', 'js', rel), 'utf8');
  vm.runInThisContext(code, { filename: rel });
}
"""


def node_harness(body, *scripts):
    prelude = COMMON_SHIM.replace("__ROOT__", json.dumps(str(ROOT)))
    loads = "\n".join(f"loadScript({json.dumps(s)});" for s in scripts)
    return f"""{prelude}
{loads}
(async () => {{
{body}
}})().catch((e) => {{ console.error(e && e.stack ? e.stack : String(e)); process.exit(1); }});
"""


class TestBatch3Group2(unittest.TestCase):
    def test_sm01_pitch_warp_fallback_includes_anchors_and_mode(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 16,
  tracks: [{ id: 't1', name: 'Vox', kind: 'audio', real: true, clips: [{ id: 'c1', name: 'Lead', kind: 'audio', real: true, start: 2, len: 4, offs: 0, offS: 24000, fadeIn: 0, fadeOut: 0, warpMode: 'crisp' }], sends: [], devices: [] }],
  returns: [], master: { id: 'm', isMaster: true, sends: [], devices: [] }, locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
HX.mcp.connected = true;
HX.mcp.tools = ['region_set_warp', 'region_get_warp', 'take_list'];
const warpCalls = [];
HX.mcp.call = async (tool, args) => {
  warpCalls.push({ tool, args });
  if (tool === 'region_get_warp') return { regionId: 'c1', warped: false, anchors: [] };
  if (tool === 'take_list') return { sampleRate: 48000, comp: { regions: [{ regionId: 'c1', startSamples: 24000 }] }, takes: [] };
  if (tool === 'region_set_warp') {
    if (!Array.isArray(args.anchors) || !args.anchors.length) throw new Error('Missing anchors');
    return { regionId: 'c1', warped: true, anchors: args.anchors };
  }
  return {};
};
const syncCall = HX.opHandlers.clipPitch.call({ trackId: 't1', key: 'c1' }, 5);
await HX.commit('Pitch +5', [{ trackId: 't1', param: 'clipPitch', key: 'c1', before: 0, after: 5 }]);
const clip = HX.findClip('c1').clip;
// Also test preserving cached warp anchors when already present
HX.warp = {
  getCached: () => ({ warped: true, anchors: [{ source_time: 1.0, timeline_time: 2.0 }, { source_time: 2.5, timeline_time: 3.5 }] }),
  sourceOffset: () => 1.0,
};
const cachedCall = HX.opHandlers.clipDetune.call({ trackId: 't1', key: 'c1' }, -15);
console.log(JSON.stringify({ syncCall, warpCalls, clipPitch: clip.pitch, cachedCall }));
""", "util.js", "timemap.js", "store.js", "regions.js"))
        self.assertEqual(out["syncCall"]["tool"], "region_set_warp")
        self.assertEqual(out["syncCall"]["args"]["mode"], "crisp")
        self.assertEqual(len(out["syncCall"]["args"]["anchors"]), 2)
        self.assertAlmostEqual(out["syncCall"]["args"]["anchors"][0]["source_time"], 0.5, places=4)
        self.assertAlmostEqual(out["syncCall"]["args"]["anchors"][0]["timeline_time"], 1.0, places=4)
        self.assertAlmostEqual(out["syncCall"]["args"]["anchors"][1]["timeline_time"], 3.0, places=4)
        set_call = [c for c in out["warpCalls"] if c["tool"] == "region_set_warp"][0]
        self.assertEqual(set_call["args"]["semitones"], 5)
        self.assertTrue(len(set_call["args"]["anchors"]) >= 2)
        self.assertEqual(out["clipPitch"], 5)
        self.assertEqual(out["cachedCall"]["args"]["cents"], -15)
        self.assertEqual(len(out["cachedCall"]["args"]["anchors"]), 2)
        self.assertEqual(out["cachedCall"]["args"]["anchors"][0]["source_time"], 1.0)

    def test_sm09_insert_midi_track_preserves_history_during_async_reload_and_immediate_undo(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 16,
  tracks: [{ id: 't1', name: 'Drums', kind: 'audio', real: true, clips: [], devices: [], sends: [] }],
  returns: [], master: { id: 'm', isMaster: true, devices: [], sends: [] }, locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
HX.S.history = [{ label: 'Prior Edit', ops: [] }];
const wrap = document.createElement('div'); wrap.id = 'viewArrange'; document.body.appendChild(wrap);
const mcpCalls = [];
let engineTracks = [{ id: 't1', name: 'Drums', kind: 'audio' }];
HX.mcp.connected = true;
HX.mcp.tools = ['tracks_add', 'track_remove'];
HX.mcp.has = (n) => HX.mcp.tools.includes(n);
HX.mcp.call = async (tool, args) => {
  mcpCalls.push({ tool, args });
  if (tool === 'tracks_add') {
    engineTracks.push({ id: 't_midi_new', name: 'MIDI 1', kind: 'midi' });
    return { created: { count: 1 } }; // Intentionally omit id to verify beforeIds diff reconciliation
  }
  if (tool === 'track_remove') {
    engineTracks = engineTracks.filter((x) => x.id !== args.track_id);
    return { removed: args.track_id };
  }
  return {};
};
HX.liveEngine = { touch() {}, afterChange() {}, send() { return undefined; } };
HX.loadFromEngine = async () => {
  await new Promise((r) => setTimeout(r, 20));
  HX.S.session.tracks = engineTracks.map((x) => ({ id: x.id, name: x.name, kind: x.kind, real: true, clips: [], devices: [], sends: [], height: 60, faderDb: 0, pan: 0 }));
  HX.S.history = []; HX.S.future = []; HX.S.ui.zoom = 4;
  HX.emit('session');
  return HX.S.session;
};
HX.mountArrange();
HX.S.ui.zoom = 24;
// Trigger background async poll reload right as Insert MIDI Track runs
const roguePoll = HX.loadFromEngine();
HX.addTrack('midi');
// Trigger immediate Undo right after addTrack (while reload is in-flight)
const undoProm = HX.undo();
await Promise.all([roguePoll, undoProm]);
const labelsAfterAddThenUndo = HX.S.history.map((h) => h.label);
const finalIds = HX.S.session.tracks.map((t) => t.id);
console.log(JSON.stringify({ mcpCalls, labelsAfterAddThenUndo, finalIds, zoom: HX.S.ui.zoom }));
""", "util.js", "timemap.js", "store.js", "tempogrid.js", "regions.js", "trackview.js", "arrange.js"))
        tools = [c["tool"] for c in out["mcpCalls"]]
        self.assertEqual(tools, ["tracks_add", "track_remove"])
        self.assertEqual(out["mcpCalls"][1]["args"]["track_id"], "t_midi_new")
        self.assertEqual(out["labelsAfterAddThenUndo"], ["Prior Edit"])
        self.assertEqual(out["finalIds"], ["t1"])
        self.assertEqual(out["zoom"], 24)

    def test_arr01_sample_tolerant_eps_and_live_engine_execution_with_rollback(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', tempo: 128, sampleRate: 48000, lengthBeats: 32,
  tracks: [{
    id: 't1', name: 'Vox', kind: 'audio', real: true,
    clips: [
      // Boundary quantized by 1 sample (~4.4e-5 beats): must NOT leave a 1-sample sliver
      { id: 'c1', name: 'A', start: 0, len: 4 + 1 / 22500, real: true, offs: 0, fadeIn: 0, fadeOut: 0 },
      { id: 'c2', name: 'Span', start: 6, len: 6, real: true, offs: 0, fadeIn: 0, fadeOut: 0 },
    ],
    devices: [], sends: [],
  }],
  returns: [], master: { id: 'm', isMaster: true, devices: [], sends: [] },
  loop: { on: true, start: 4, end: 8 },
};
const calls = [];
let seq = 10;
HX.mcp.connected = true;
HX.mcp.tools = ['region_split', 'region_move_to_sample', 'region_resize_samples', 'region_remove', 'region_copy_to_sample', 'track_get_regions', 'session_undo', 'session_redo'];
HX.mcp.has = (n) => HX.mcp.tools.includes(n);
HX.mcp.trackRegions = async () => ({
  regions: [
    { regionId: 'c1', startSample: 0, lengthSamples: 90001 },
    { regionId: 'c2', startSample: 135000, lengthSamples: 135000 },
  ],
});
HX.mcp.call = async (tool, args) => {
  calls.push({ tool, args });
  if (tool === 'region_split') return { rightRegionId: 'r_' + (++seq) };
  if (tool === 'session_undo') return { undoDepthBefore: 1, undoDepthAfter: 0, nextRedo: 'split region' };
  return {};
};
HX.timeOps.insertSilence({ start: 4, end: 8 });
await new Promise((r) => setTimeout(r, 20));
const clipsAfterInsert = HX.S.session.tracks[0].clips.map((c) => ({ start: c.start, len: c.len }));
const opSteps = HX.S.history[0].ops[0].engineSteps.slice();

// Verify deleteTime batch & failure rollback
calls.length = 0;
let failOnMove = true;
HX.mcp.call = async (tool, args) => {
  calls.push({ tool, args });
  if (tool === 'region_split') return { rightRegionId: 'r_split' };
  if (tool === 'region_move_to_sample' && failOnMove) throw new Error('disk busy');
  return {};
};
HX.timeOps.deleteTime({ start: 4, end: 12 });
await new Promise((r) => setTimeout(r, 20));
const rollbackUndos = calls.filter((c) => c.tool === 'session_undo').length;

// Verify session_insert_time path when engine advertises it
calls.length = 0;
HX.mcp.tools.push('session_insert_time');
HX.timeOps.insertSilence({ start: 2, end: 4 });
await new Promise((r) => setTimeout(r, 20));
console.log(JSON.stringify({ clipsAfterInsert, opSteps, rollbackUndos, insertToolCall: calls.find((c) => c.tool === 'session_insert_time') }));
""", "util.js", "timemap.js", "store.js", "time_ops.js"))
        self.assertEqual(len(out["clipsAfterInsert"]), 2)
        self.assertAlmostEqual(out["clipsAfterInsert"][0]["start"], 0, places=4)
        self.assertAlmostEqual(out["clipsAfterInsert"][1]["start"], 10, places=4)
        self.assertNotIn("region_split", out["opSteps"])
        self.assertGreaterEqual(len(out["opSteps"]), 1)
        self.assertGreater(out["rollbackUndos"], 0)
        self.assertIsNotNone(out["insertToolCall"])

    def test_arr02_bounce_resolves_session_path_when_session_dir_null(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 16, dir: null, path: null,
  tracks: [{ id: 't1', name: 'Lead Vox', kind: 'audio', real: true, clips: [{ id: 'c1', start: 0, len: 4 }], devices: [], sends: [] }],
  returns: [], master: { id: 'm', isMaster: true, devices: [], sends: [] }, locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
const calls = [];
HX.mcp.connected = true;
HX.mcp.has = () => true;
HX.mcp.call = async (tool, args) => {
  calls.push({ tool, args });
  if (tool === 'session_get_info') return { sessionName: 'Demo', sessionPath: '/sessions/MySong/MySong.ardour' };
  if (tool === 'track_bounce') return { ok: true, path: args.path };
  return {};
};
HX.api = { inApp: false };
await HX.bounceTrack(HX.S.session.tracks[0]);
HX.S.session.dir = null; HX.S.session.path = null;
await HX.bounceTrackInPlace(HX.S.session.tracks[0]);
console.log(JSON.stringify({ bounceCalls: calls.filter((c) => c.tool === 'track_bounce').map((c) => c.args.path) }));
""", "util.js", "timemap.js", "store.js", "tempogrid.js", "arrange.js", "mixer.js"))
        self.assertEqual(len(out["bounceCalls"]), 2)
        self.assertTrue(out["bounceCalls"][0].startswith("/sessions/MySong/export/Lead_Vox"))
        self.assertTrue(out["bounceCalls"][0].endswith(".wav"))
        self.assertTrue(out["bounceCalls"][1].startswith("/sessions/MySong/export/Lead_Vox"))
        self.assertTrue(out["bounceCalls"][1].endswith(".wav"))
        self.assertNotIn("~", out["bounceCalls"][1])

    def test_arr03_arr05_locator_location_id_sync_jump_history_and_section_removal(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 64,
  tracks: [], returns: [], master: { id: 'm', isMaster: true, sends: [], devices: [] },
  locators: [
    { id: 'tinymu-sec-0', beat: 0, name: 'Intro (Am)', scale: 'Am', autoSection: true },
  ],
  sections: [
    { name: 'Intro', start: 0, len: 32, scale: 'Am', chords: 'Am-F', source: 'tinymu-229m' },
    { name: 'Verse 1', start: 32, len: 32, scale: 'Am', chords: 'Dm-Em', source: 'tinymu-229m' },
  ],
  loop: { on: false, start: 0, end: 4 },
};
const calls = [];
let nextLid = 70;
HX.mcp.connected = true;
HX.mcp.tools = ['markers_add', 'markers_rename_by_location_id', 'markers_delete_by_location_id', 'markers_list'];
HX.mcp.has = (n) => HX.mcp.tools.includes(n);
HX.mcp.call = async (tool, args) => {
  calls.push({ tool, args });
  if (tool === 'markers_add') return { locationId: ++nextLid };
  if (tool === 'markers_list') return { markers: [] };
  return { ok: true };
};
await HX.locators.add(16, 'Drop');
const addedId = HX.locators.list().find((l) => l.name === 'Drop').id;
await HX.locators.rename(addedId, 'Big Drop');
// Check op.after.locationId on history entry & jump back 2 steps cleanly
const opAfterLocId = HX.S.history[0].ops[0].after.locationId;
const items = HX.historyItems ? HX.historyItems() : null;
const jumpRes = items ? await HX.jumpHistory(items[items.length - 1]) : { ok: await HX.undo().then(() => HX.undo()) };
const locsAfterJump = HX.locators.list().map((l) => l.name);
// ARR-05: deleting section locator removes matching section banner cleanly, undo restores it
await HX.locators.remove('tinymu-sec-0');
const secsAfterRemove = HX.S.session.sections.map((s) => s.name);
await HX.undo();
const secsAfterUndo = HX.S.session.sections.map((s) => s.name);
console.log(JSON.stringify({ calls, opAfterLocId, jumpOk: jumpRes.ok !== false, locsAfterJump, secsAfterRemove, secsAfterUndo }));
""", "util.js", "timemap.js", "store.js", "locators.js", "history.js"))
        self.assertEqual(out["opAfterLocId"], 71)
        self.assertTrue(out["jumpOk"])
        self.assertEqual(out["locsAfterJump"], ["Intro (Am)"])
        tools = [c["tool"] for c in out["calls"]]
        self.assertEqual(tools[:4], ["markers_add", "markers_rename_by_location_id", "markers_rename_by_location_id", "markers_delete_by_location_id"])
        self.assertEqual(out["calls"][3]["args"], {"locationId": 71})
        self.assertEqual(out["secsAfterRemove"], ["Verse 1"])
        self.assertEqual(out["secsAfterUndo"], ["Intro", "Verse 1"])

    def test_arr04_loop_clip_prevents_overlap_and_retains_2x_across_refresh_regions(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 32,
  tracks: [{
    id: 't1', name: 'Drums', kind: 'audio', real: true,
    clips: [
      { id: 'r1', name: 'LoopA', kind: 'audio', real: true, source: 'loop.wav', start: 0, len: 4, pos: 0, lenS: 96000, fadeIn: 0, fadeOut: 0 },
      { id: 'r_block', name: 'Blocker', kind: 'audio', real: true, source: 'b.wav', start: 4, len: 2, pos: 96000, lenS: 48000, fadeIn: 0, fadeOut: 0 },
    ],
    devices: [], sends: [],
  }],
  returns: [], master: { id: 'm', isMaster: true, devices: [], sends: [] }, locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
// Adjacent blocker at beat 4 prevents overlapping Loop x2
const blockedOk = HX.setClipLoop('r1', true, 2);
// Remove blocker, run Loop x2 on live engine with refreshRegions returning original + copy
HX.S.session.tracks[0].clips.pop();
HX.mcp.connected = true;
HX.mcp.tools = ['region_copy_to_sample', 'track_get_regions', 'region_remove', 'region_get_info', 'session_undo'];
HX.mcp.call = async (tool, args) => {
  if (tool === 'region_copy_to_sample') return { regionId: 'r1_copy1' };
  if (tool === 'region_get_info') return { fadeInSamples: 64, fadeOutSamples: 64, audio: { gainDb: 0 } };
  if (tool === 'session_undo') return { undoDepthBefore: 1, undoDepthAfter: 0, nextRedo: 'copy region' };
  return {};
};
let engineMode = 'looped';
HX.mcp.trackRegions = async () => ({
  regions: engineMode === 'looped'
    ? [
        { regionId: 'r1', name: 'LoopA', startSample: 0, lengthSamples: 96000, sourceName: 'loop.wav', type: 'audio' },
        { regionId: 'r1_copy1', name: 'LoopA.1', startSample: 96000, lengthSamples: 96000, sourceName: 'loop.wav', type: 'audio' },
      ]
    : [{ regionId: 'r1', name: 'LoopA', startSample: 0, lengthSamples: 96000, sourceName: 'loop.wav', type: 'audio' }],
});
const loopOk = HX.setClipLoop('r1', true, 2);
await new Promise((r) => setTimeout(r, 25));
const clipsAfterLoopRefresh = HX.S.session.tracks[0].clips.map((c) => ({ id: c.id, loop: !!c.loop, repeats: c.loopRepeats, len: c.len, baseLen: c.loopBaseLen }));
engineMode = 'unlooped';
await HX.undo();
const clipsAfterUndo = HX.S.session.tracks[0].clips.map((c) => ({ id: c.id, loop: !!c.loop, len: c.len }));
console.log(JSON.stringify({ blockedOk, loopOk, clipsAfterLoopRefresh, clipsAfterUndo }));
""", "util.js", "timemap.js", "store.js", "regions.js"))
        self.assertFalse(out["blockedOk"])
        self.assertTrue(out["loopOk"])
        self.assertEqual(out["clipsAfterLoopRefresh"], [{"id": "r1", "loop": True, "repeats": 2, "len": 8, "baseLen": 4}])
        self.assertEqual(out["clipsAfterUndo"], [{"id": "r1", "loop": False, "len": 4}])

    def test_arr06_crop_clip_midi_commits_undoable_midi_note_edit(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 16,
  tracks: [{
    id: 't1', name: 'Synth', kind: 'midi', real: true,
    clips: [{
      id: 'm1', name: 'Lead', kind: 'midi', real: true, start: 0, len: 4, offs: 0,
      notes: [
        { noteId: 'n1', t: -1, len: 0.5, pitch: 60, vel: 100 },
        { noteId: 'n2', t: 1, len: 4, pitch: 64, vel: 100 },
        { noteId: 'n3', t: 5, len: 1, pitch: 67, vel: 100 },
      ],
    }],
    devices: [], sends: [],
  }],
  returns: [], master: { id: 'm', isMaster: true, devices: [], sends: [] }, locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
const calls = [];
HX.mcp.connected = true;
HX.mcp.tools = ['midi_note_edit'];
HX.mcp.call = async (tool, args) => { calls.push({ tool, args }); return { summary: { changed: 1, deleted: 2 } }; };
await HX.cropClip('m1');
const afterCrop = HX.findClip('m1').clip.notes.slice();
HX.mcp.connected = false;
await HX.undo();
const afterUndo = HX.findClip('m1').clip.notes.slice();
console.log(JSON.stringify({ histLen: HX.S.history.length, calls, afterCrop, afterUndo }));
""", "util.js", "timemap.js", "store.js", "tempogrid.js", "arrange.js"))
        self.assertEqual(len(out["calls"]), 1)
        self.assertEqual(out["calls"][0]["tool"], "midi_note_edit")
        self.assertEqual(len(out["afterCrop"]), 1)
        self.assertEqual(out["afterCrop"][0]["len"], 3)
        self.assertEqual(len(out["afterUndo"]), 3)

    def test_arr07_arr08_reverse_lineage_and_fade_shapes_survive_refresh(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', path: '/sessions/Demo/Demo.ardour', tempo: 120, sampleRate: 48000, lengthBeats: 16,
  tracks: [{
    id: 't1', name: 'Vox', kind: 'audio', real: true,
    clips: [{ id: 'r1', name: 'Vox', kind: 'audio', real: true, source: 'vox.wav', start: 0, len: 4, pos: 0, lenS: 96000, fadeIn: 0.5, fadeOut: 0.25, fadeInShape: 'log', fadeOutShape: 'exp' }],
    devices: [], sends: [],
  }],
  returns: [], master: { id: 'm', isMaster: true, devices: [], sends: [] }, locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
HX.mcp.connected = true;
HX.mcp.tools = ['region_reverse', 'region_set_fades', 'region_get_info', 'track_get_regions'];
HX.mcp.has = (n) => HX.mcp.tools.includes(n);
let currentRegionId = 'r1';
HX.mcp.call = async (tool, args) => {
  if (tool === 'region_reverse') {
    currentRegionId = 'r1_rev';
    return { newRegionId: 'r1_rev' };
  }
  if (tool === 'region_get_info') {
    return { fadeInSamples: 12000, fadeOutSamples: 6000, audio: { gainDb: 0 } };
  }
  if (tool === 'region_set_fades') {
    return { fadeIn: { lengthSamples: args.fade_in_samples }, fadeOut: { lengthSamples: args.fade_out_samples } };
  }
  return {};
};
HX.mcp.trackRegions = async () => ({
  regions: [{ regionId: currentRegionId, name: 'Vox', startSample: 0, lengthSamples: 96000, sourceName: 'vox_rev.wav', type: 'audio' }],
});
// First trigger regionFades commit AFTER engine reports fades (engineFades = true)
await HX.readRegionInfo(HX.findClip('r1').clip);
await HX.commit('Fade shape', [{
  trackId: 't1', param: 'regionFades', key: 'r1',
  before: { fin: 0.5, fout: 0.25, shapeIn: 'log', shapeOut: 'exp' },
  after: { fin: 0.5, fout: 0.25, shapeIn: 's_curve', shapeOut: 'fast' },
}]);
// Then reverse: engine swaps regionId r1 -> r1_rev; refreshRegions must preserve reversed=true and fade shapes
await HX.batchd.reverseRegion(HX.S.session.tracks[0], HX.findClip('r1').clip);
const clipAfterRev = HX.findClip('r1_rev').clip;
// Rebuild clip via regionToClip for original r1 from localStorage fadeMemo
const rebuiltR1 = HX.regionToClip({ regionId: 'r1', name: 'Vox', startSample: 0, lengthSamples: 96000, sourceName: 'vox.wav', type: 'audio' }, 48000, 120);
console.log(JSON.stringify({
  revId: clipAfterRev.id,
  reversed: !!clipAfterRev.reversed,
  revShapeIn: clipAfterRev.fadeInShape,
  revShapeOut: clipAfterRev.fadeOutShape,
  rebuiltShapeIn: rebuiltR1.fadeInShape,
  rebuiltShapeOut: rebuiltR1.fadeOutShape,
}));
""", "util.js", "timemap.js", "store.js", "regions.js", "batchd.js"))
        self.assertEqual(out["revId"], "r1_rev")
        self.assertTrue(out["reversed"])
        self.assertEqual(out["revShapeIn"], "s_curve")
        self.assertEqual(out["revShapeOut"], "fast")
        self.assertEqual(out["rebuiltShapeIn"], "s_curve")
        self.assertEqual(out["rebuiltShapeOut"], "fast")

    def test_arr09_xfade_draw_bounds_touching_and_overlapping(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 16,
  tracks: [{
    id: 't1', name: 'Vox', kind: 'audio',
    clips: [
      { id: 'c1', name: 'A', kind: 'audio', start: 0, len: 4, fadeIn: 0, fadeOut: 0.5 },
      { id: 'c2', name: 'B', kind: 'audio', start: 4, len: 4, fadeIn: 0.25, fadeOut: 0 },
      { id: 'c3', name: 'C', kind: 'audio', start: 10, len: 4, fadeIn: 0, fadeOut: 0.4 },
      { id: 'c4', name: 'D', kind: 'audio', start: 13.5, len: 4, fadeIn: 0.4, fadeOut: 0 },
    ],
  }],
};
HX.S.ui.zoom = 100;
const moves = [];
const ctx = {
  save() {}, restore() {}, beginPath() {}, closePath() {}, stroke() {}, fill() {},
  moveTo(x, y) { moves.push(['M', x, y]); },
  lineTo(x, y) { moves.push(['L', x, y]); },
};
HX.xfade.drawTrack(ctx, { t: HX.S.session.tracks[0], y: 0, hgt: 60 }, {
  X: (b) => b * 100, w: 2000,
  colors: { '--acc': '#fa0', '--bg0': '#111' },
});
// Touching pair (c1/c2): [center - left.fadeOut, center + right.fadeIn] = [3.5, 4.25] -> [350, 425]
// Overlapping pair (c3/c4): [right.start, left.start + left.len] = [13.5, 14.0] -> [1350, 1400]
console.log(JSON.stringify({ moves }));
""", "util.js", "timemap.js", "store.js", "xfade.js"))
        xs = sorted({pt[1] for pt in out["moves"] if pt[0] in ("M", "L") and pt[2] in (13, 59)})
        # Touching X endpoints: 350 and 425 (NOT symmetric 375..425 or 350..450)
        self.assertIn(350, xs)
        self.assertIn(425, xs)
        self.assertNotIn(450, xs)
        # Overlapping X endpoints: 1350 and 1400
        self.assertIn(1350, xs)
        self.assertIn(1400, xs)

    def test_mix10_stream_bus_hidden_from_regular_track_send_rows(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 16,
  tracks: [
    { id: 't1', name: 'Vox', kind: 'audio', color: '#e05a54', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, devices: [], sends: [{ index: 0, name: 'Stream', targetId: 'bus_stream', db: 0 }] },
    { id: 't2', name: 'Stream', kind: 'audio', color: '#56a6cf', faderDb: 0, pan: 0, mute: false, solo: false, arm: false, devices: [], sends: [] },
  ],
  returns: [
    { id: 'ret_verb', name: 'Reverb', isReturn: true, color: '#5ba8a0', faderDb: 0, pan: 0, devices: [], sends: [] },
    { id: 'bus_stream', name: 'Stream', isReturn: true, isStream: true, color: '#5ba8a0', faderDb: 0, pan: 0, devices: [], sends: [] },
  ],
  master: { id: 'm', name: 'Master', isMaster: true, faderDb: 0, devices: [], sends: [{ index: 0, name: 'Stream', targetId: 'bus_stream', db: 0 }] },
  locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
const mount = document.createElement('div'); mount.id = 'viewMixer'; document.body.appendChild(mount);
HX.mountMixer();
const voxStrip = mount.querySelector('[aria-label="Vox"]');
const sendTexts = voxStrip ? voxStrip.querySelectorAll('.send-top').map((el) => JSON.stringify(el)) : [];
const streamAudioTrackDetected = HX.streamOut.isStreamBus(HX.S.session.tracks[1]);
const streamRetDetected = HX.streamOut.isStreamBus(HX.S.session.returns[1]);
console.log(JSON.stringify({ sendCount: sendTexts.length, sendTexts: sendTexts.join('|'), streamAudioTrackDetected, streamRetDetected }));
""", "util.js", "timemap.js", "store.js", "streamout.js", "mixer.js"))
        self.assertEqual(out["sendCount"], 2)          # the song's own Reverb, and Delay still on offer
        self.assertIn("Rev", out["sendTexts"])
        self.assertNotIn("Stream", out["sendTexts"])
        self.assertNotIn("STRE", out["sendTexts"])
        self.assertFalse(out["streamAudioTrackDetected"])
        self.assertTrue(out["streamRetDetected"])

    def test_win04_windows_and_unc_paths_across_modules(self):
        out = run_node(self, node_harness(r"""
HX.S.session = {
  name: 'WinSong', dir: 'C:\\Sessions\\WinSong', tempo: 120, sampleRate: 48000, lengthBeats: 16,
  tracks: [{ id: 't1', name: 'Vox', kind: 'audio', real: true, clips: [{ id: 'c1', start: 0, len: 4 }], devices: [], sends: [] }],
  returns: [], master: { id: 'm', isMaster: true, devices: [], sends: [] }, locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
// 1. regions.js importAudio basename from Windows backslash path
HX.mcp.connected = true;
HX.mcp.call = async (tool) => (tool === 'session_import_audio' ? { imported: [{ path: 'C:\\Audio\\LeadVox.wav' }] } : {});
HX.loadFromEngine = async () => HX.S.session;
await HX.importAudio(['C:\\Audio\\LeadVox.wav']);
const importLabel = HX.S.history[HX.S.history.length - 1].label;

// 2. mixer.js bounceTrackInPlace uses Windows backslash separator cleanly
HX.mcp.connected = false;
const bWin = await HX.bounceTrackInPlace(HX.S.session.tracks[0]);
HX.S.session.dir = '\\\\nas\\Studio\\UncSong';
const bUnc = await HX.bounceTrackInPlace(HX.S.session.tracks[0]);

// 3. arrange.js openImport accepts UNC path \\server\share\file.wav & Windows C:\ path while rejecting relative paths
const wrap = document.createElement('div'); wrap.id = 'viewArrange'; document.body.appendChild(wrap);
HX.mountArrange();
HX.mcp.connected = true;
document.querySelector('#importBtn').click();
const pop = document.body.querySelector('.connect-pop');
const ta = pop.querySelector('textarea');
const errEl = pop.querySelector('.err');
const goBtn = pop.querySelector('.btn.imp-go');
ta.value = 'relative\\track.wav';
await goBtn.click();
const relErr = errEl.textContent;
ta.value = '\\\\server\\share\\audio\\stem.wav\nC:\\Audio\\Kick.wav';
let importedPaths = null;
HX.importAudio = async (paths) => { importedPaths = paths; return { imported: [], failed: [] }; };
await goBtn.click();
const uncAllowedErr = errEl.textContent;

// 4. gen_sidebar.js session_dir extraction handles C:\Sessions\WinSong\WinSong.ardour
HX.S.session.dir = null;
HX.S.session.path = 'C:\\Sessions\\WinSong\\WinSong.ardour';
HX.api = { get: async () => ({}) };
HX.mountGenSidebar = HX.genSidebar && HX.genSidebar.getSessionContext ? null : true;
console.log(JSON.stringify({ importLabel, winBouncePath: bWin.path, uncBouncePath: bUnc.path, relErr, importedPaths, uncAllowedErr }));
""", "util.js", "timemap.js", "store.js", "tempogrid.js", "regions.js", "trackview.js", "arrange.js", "mixer.js"))
        self.assertEqual(out["importLabel"], "Import LeadVox.wav")
        self.assertTrue(out["winBouncePath"].startswith("C:\\Sessions\\WinSong\\export\\Vox"))
        self.assertTrue(out["uncBouncePath"].startswith("\\\\nas\\Studio\\UncSong\\export\\Vox"))
        self.assertIn("Use full paths", out["relErr"])
        self.assertEqual(out["importedPaths"], ["\\\\server\\share\\audio\\stem.wav", "C:\\Audio\\Kick.wav"])
        # the song's folder is found in one place, and a Windows path keeps its backslashes
        parts_js = (JS / "song_parts.js").read_text(encoding="utf-8")
        self.assertIn(".replace(/[\\\\/][^\\\\/]+\\.ardour$/i, '')", parts_js)

    def test_r_b3_5_loop_redo_and_unloop_undo_reabsorb_engine_copies(self):
        out = run_node(self, node_harness(r"""
const spb = 24000;
let seq = 1;
let regs = [{ regionId: 'r1', name: 'Beat', type: 'audio', sourceName: 'beat.wav', startSample: 0, lengthSamples: 4 * spb }];
let undo = [], redo = [];
const cloneRegs = () => regs.map((r) => Object.assign({}, r));
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 32,
  tracks: [{ id: 't1', name: 'A', kind: 'audio', real: true, clips: [{ id: 'r1', name: 'Beat', kind: 'audio', source: 'beat.wav', real: true, start: 0, len: 4, pos: 0, lenS: 4 * spb }], devices: [], sends: [] }],
  returns: [], master: { id: 'm', isMaster: true, devices: [], sends: [] }, locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
HX.mcp.connected = true;
HX.mcp.tools = ['region_copy_to_sample', 'region_remove', 'region_get_info', 'track_get_regions', 'session_undo', 'session_redo'];
HX.mcp.has = (t) => HX.mcp.tools.includes(t);
HX.mcp.trackRegions = async () => ({ regions: cloneRegs() });
HX.mcp.call = async (tool, args) => {
  if (tool === 'region_get_info') return { gainDb: 0, fadeInSamples: 64, fadeOutSamples: 64 };
  if (tool === 'region_copy_to_sample') {
    undo.push({ n: 'copy region', s: cloneRegs() }); redo = [];
    const newId = 'r' + (++seq);
    regs.push({ regionId: newId, name: 'Beat.' + (seq - 1), type: 'audio', sourceName: 'beat.wav', startSample: args.sample, lengthSamples: 4 * spb });
    return { regionId: newId, undoStep: 'copy region' };
  }
  if (tool === 'region_remove') {
    undo.push({ n: 'remove region', s: cloneRegs() }); redo = [];
    regs = regs.filter((r) => r.regionId !== (args.region_id || args.regionId));
    return { undoStep: 'remove region' };
  }
  if (tool === 'session_undo') {
    const x = undo.pop(); redo.push({ n: x.n, s: cloneRegs() }); regs = x.s;
    return { undoDepthBefore: undo.length + 1, undoDepthAfter: undo.length, nextRedo: x.n };
  }
  if (tool === 'session_redo') {
    const x = redo.pop(); undo.push({ n: x.n, s: cloneRegs() }); regs = x.s;
    return { redoDepthBefore: redo.length + 1, redoDepthAfter: redo.length, nextUndo: x.n };
  }
  return {};
};
const t = HX.S.session.tracks[0];
const snap = () => t.clips.map((c) => ({ id: c.id, len: c.len, loop: !!c.loop, repeats: c.loopRepeats || 1 }));

HX.setClipLoop('r1', true, 2);
await new Promise((r) => setTimeout(r, 40));
const afterLoop = snap();

await HX.undo();
const afterUndoLoop = snap();

await HX.redo();
const afterRedoLoop = snap();

await HX.undo();
const afterUndoLoop2 = snap();

await HX.redo();
HX.setClipLoop('r1', false);
await new Promise((r) => setTimeout(r, 40));
const afterUnloop = snap();

await HX.undo();
const afterUndoUnloop = snap();

await HX.redo();
const afterRedoUnloop = snap();

console.log(JSON.stringify({
  afterLoop, afterUndoLoop, afterRedoLoop, afterUndoLoop2,
  afterUnloop, afterUndoUnloop, afterRedoUnloop,
}));
""", "util.js", "timemap.js", "store.js", "regions.js"))
        self.assertEqual(out["afterLoop"], [{"id": "r1", "len": 8, "loop": True, "repeats": 2}])
        self.assertEqual(out["afterUndoLoop"], [{"id": "r1", "len": 4, "loop": False, "repeats": 1}])
        self.assertEqual(out["afterRedoLoop"], [{"id": "r1", "len": 8, "loop": True, "repeats": 2}])
        self.assertEqual(out["afterUndoLoop2"], [{"id": "r1", "len": 4, "loop": False, "repeats": 1}])
        self.assertEqual(out["afterUnloop"], [{"id": "r1", "len": 4, "loop": False, "repeats": 1}])
        self.assertEqual(out["afterUndoUnloop"], [{"id": "r1", "len": 8, "loop": True, "repeats": 2}])
        self.assertEqual(out["afterRedoUnloop"], [{"id": "r1", "len": 4, "loop": False, "repeats": 1}])

    def test_r_b3_6_reverse_undo_redo_preserves_reversed_lineage(self):
        out = run_node(self, node_harness(r"""
const spb = 24000;
let revSeq = 1;
let regs = [{ regionId: 'r1', name: 'Vocal', type: 'audio', startSample: 0, lengthSamples: 4 * spb }];
let undo = [], redo = [];
const cloneRegs = () => regs.map((r) => Object.assign({}, r));
HX.S.session = {
  name: 'Demo', tempo: 120, sampleRate: 48000, lengthBeats: 32,
  tracks: [{ id: 't1', name: 'A', kind: 'audio', real: true, clips: [{ id: 'r1', name: 'Vocal', kind: 'audio', real: true, start: 0, len: 4, pos: 0, lenS: 4 * spb, reversed: false }], devices: [], sends: [] }],
  returns: [], master: { id: 'm', isMaster: true, clips: [], devices: [], sends: [] }, locators: [], sections: [], loop: { on: false, start: 0, end: 4 },
};
HX.mcp.connected = true;
HX.mcp.tools = ['region_reverse', 'region_get_info', 'track_get_regions', 'session_undo', 'session_redo'];
HX.mcp.has = (t) => HX.mcp.tools.includes(t);
HX.mcp.trackRegions = async () => ({ regions: cloneRegs() });
HX.mcp.call = async (tool) => {
  if (tool === 'region_get_info') return { gainDb: 0, fadeInSamples: 64, fadeOutSamples: 64 };
  if (tool === 'region_reverse') {
    undo.push({ n: 'reverse region', s: cloneRegs() }); redo = [];
    const nid = 'r' + (++revSeq);
    regs = [{ regionId: nid, name: 'Vocal', type: 'audio', startSample: 0, lengthSamples: 4 * spb }];
    return { newRegionId: nid };
  }
  if (tool === 'session_undo') {
    const x = undo.pop(); redo.push({ n: x.n, s: cloneRegs() }); regs = x.s;
    return { undoDepthBefore: undo.length + 1, undoDepthAfter: undo.length, nextRedo: x.n };
  }
  if (tool === 'session_redo') {
    const x = redo.pop(); undo.push({ n: x.n, s: cloneRegs() }); regs = x.s;
    return { redoDepthBefore: redo.length + 1, redoDepthAfter: redo.length, nextUndo: x.n };
  }
  return {};
};
const t = HX.S.session.tracks[0];
const clipSnap = () => ({ id: t.clips[0].id, reversed: t.clips[0].reversed });

await HX.reverseClip('r1');
const afterRev1 = clipSnap();

await HX.undo();
const afterUndo1 = clipSnap();

await HX.redo();
const afterRedo1 = clipSnap();

await HX.undo();
const afterUndo2 = clipSnap();

await HX.redo();
await HX.reverseClip('r2');
const afterRev2 = clipSnap();

await HX.undo();
const afterUndoRev2 = clipSnap();

await HX.redo();
const afterRedoRev2 = clipSnap();

console.log(JSON.stringify({
  afterRev1, afterUndo1, afterRedo1, afterUndo2,
  afterRev2, afterUndoRev2, afterRedoRev2,
}));
""", "util.js", "timemap.js", "store.js", "regions.js", "batchd.js"))
        self.assertEqual(out["afterRev1"], {"id": "r2", "reversed": True})
        self.assertEqual(out["afterUndo1"], {"id": "r1", "reversed": False})
        self.assertEqual(out["afterRedo1"], {"id": "r2", "reversed": True})
        self.assertEqual(out["afterUndo2"], {"id": "r1", "reversed": False})
        self.assertEqual(out["afterRev2"], {"id": "r3", "reversed": False})
        self.assertEqual(out["afterUndoRev2"], {"id": "r2", "reversed": True})
        self.assertEqual(out["afterRedoRev2"], {"id": "r3", "reversed": False})


if __name__ == "__main__":
    unittest.main()
