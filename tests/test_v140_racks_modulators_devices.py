"""Comprehensive v1.4.0 integration tests for S2 Device / Rack / Modulator / Sampler / Drum Rack /
Slice-to-MIDI / Real-Time MIDI FX / Warp / Clip Envelopes / Automation / Lua DSP upgrades.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw_plugins
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
JS = DAW / "js"
LUA = ROOT / "hypnomix" / "ardour" / "lua"


def _run_node(case: unittest.TestCase, files: list[str], body: str) -> dict:
    node = shutil.which("node")
    if not node:
        case.skipTest("node is not on PATH")
    dom_preamble = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
globalThis.window = window;
globalThis.localStorage = { _d: {}, getItem: function (k) { return this._d[k] || null; }, setItem: function (k, v) { this._d[k] = String(v); } };
function El(tag) {
  this.tagName = String(tag || 'div').toLowerCase();
  this.nodeType = 1;
  this.kids = [];
  this.children = this.kids;
  this.attrs = {};
  this.dataset = {};
  this.ev = {};
  this._listeners = {};
  this.textContent = '';
  this.value = '';
  this.disabled = false;
  this.hidden = false;
  this.checked = false;
  this.isConnected = true;
  this.clientWidth = 360;
  this.clientHeight = 110;
  this.width = 360;
  this.height = 110;
  this.style = { _p: {}, setProperty: function (k, v) { this._p[k] = String(v); }, removeProperty: function (k) { delete this._p[k]; } };
  var cls = {};
  this.classList = {
    add: function (n) { cls[n] = 1; },
    remove: function (n) { delete cls[n]; },
    toggle: function (n, on) { if (on) cls[n] = 1; else delete cls[n]; },
    contains: function (n) { return !!cls[n]; },
  };
}
El.prototype.setAttribute = function (k, v) {
  this.attrs[k] = String(v);
  if (k.indexOf('data-') === 0) {
    var dk = k.slice(5).replace(/-([a-z])/g, function (_, c) { return c.toUpperCase(); });
    this.dataset[dk] = String(v);
  }
};
El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
El.prototype.append = function () {
  for (var i = 0; i < arguments.length; i++) {
    var k = arguments[i];
    if (Array.isArray(k)) { for (var j = 0; j < k.length; j++) this.append(k[j]); continue; }
    if (k == null || k === false) continue;
    if (typeof k === 'string' || typeof k === 'number') { this.textContent += String(k); continue; }
    k.parentNode = this;
    this.kids.push(k);
    if (this.tagName === 'select' && this.kids.length === 1 && k.attrs && 'value' in k.attrs) this.value = k.attrs.value;
  }
};
El.prototype.prepend = function (k) { if (k != null) { k.parentNode = this; this.kids.unshift(k); } };
El.prototype.appendChild = function (k) { this.append(k); return k; };
El.prototype.removeChild = function (k) { var ix = this.kids.indexOf(k); if (ix >= 0) this.kids.splice(ix, 1); };
El.prototype.replaceChild = function (n, o) { var ix = this.kids.indexOf(o); if (ix >= 0) this.kids[ix] = n; };
El.prototype.addEventListener = function (n, f) { this.ev[n] = f; (this._listeners[n] = this._listeners[n] || []).push(f); };
El.prototype.removeEventListener = function (n, f) {
  var list = this._listeners[n];
  if (list) this._listeners[n] = list.filter(function (x) { return x !== f; });
};
El.prototype.dispatch = function (n, ev) {
  var list = this._listeners[n] || (this.ev[n] ? [this.ev[n]] : []);
  list.forEach(function (f) { f(ev || {}); });
};
El.prototype.getBoundingClientRect = function () { return { left: 0, top: 0, width: this.clientWidth || 360, height: this.clientHeight || 110 }; };
El.prototype.querySelector = function (sel) {
  var all = findAll(this, function (e) {
    if (sel[0] === '.') return e.classList && e.classList.contains(sel.slice(1));
    if (sel[0] === '#') return e.id === sel.slice(1);
    return e.tagName === sel.toLowerCase();
  });
  return all[0] || null;
};
El.prototype.querySelectorAll = function (sel) {
  return findAll(this, function (e) {
    if (sel[0] === '.') return e.classList && e.classList.contains(sel.slice(1));
    if (sel[0] === '#') return e.id === sel.slice(1);
    return e.tagName === sel.toLowerCase();
  });
};
El.prototype.getContext = function () {
  var ops = this._ctxOps = this._ctxOps || [];
  return new Proxy({}, {
    get: function (_, k) {
      if (k === '_ops') return ops;
      return function () { ops.push([k, Array.prototype.slice.call(arguments)]); };
    },
    set: function () { return true; },
  });
};
function findAll(root, pred, out) {
  out = out || [];
  if (!root || typeof root !== 'object') return out;
  if (pred(root)) out.push(root);
  (root.kids || []).forEach(function (k) { findAll(k, pred, out); });
  return out;
}
var document = globalThis.document = {
  head: new El('head'),
  body: new El('body'),
  documentElement: new El('html'),
  createElement: function (t) { return new El(t); },
  createElementNS: function (_, t) { return new El(t); },
  createTextNode: function (s) { return { nodeType: 3, textContent: String(s) }; },
  getElementById: function () { return null; },
  addEventListener: function () {},
  removeEventListener: function () {},
  querySelector: function () { return null; },
  querySelectorAll: function () { return []; },
};
globalThis.getComputedStyle = function () { return { getPropertyValue: function () { return ''; } }; };
var _listeners = {};
var HX = window.HX = globalThis.HX = {
  S: {
    session: { name: 'V140Test', tempo: 120, sampleRate: 48000, sig: [4, 4], tracks: [], returns: [], master: null },
    ui: { view: 'arrange', bottom: 'devices', zoom: 20, scrollX: 0, trackId: 't1', clipId: null },
    history: [],
    future: [],
  },
  T: { playing: false, beat: 0 },
  arrange: { dirty: false },
  opHandlers: {},
  mcp: {
    connected: false,
    tools: [],
    calls: [],
    serverInfo: { version: '0.6.0' },
    has: function (name) { return this.tools.indexOf(name) >= 0; },
    call: function (tool, args) {
      this.calls.push({ tool: tool, args: JSON.parse(JSON.stringify(args || {})) });
      if (this._handler) return Promise.resolve(this._handler(tool, args));
      return Promise.resolve({ ok: true });
    },
  },
  api: { inApp: false, post: function () { return Promise.resolve({}); } },
  clamp: function (v, a, b) { return Math.max(a, Math.min(b, v)); },
  dbToGain: function (db) { return Math.pow(10, db / 20); },
  dbToPos: function (db) { return Math.max(0, Math.min(1, (db + 60) / 66)); },
  posToDb: function (p) { return -60 + p * 66; },
  fmtDb: function (db) { return Number(db).toFixed(1); },
  fmtPan: function (p) { return p === 0 ? 'C' : (p < 0 ? 'L' + Math.round(-p * 100) : 'R' + Math.round(p * 100)); },
  css: function () { return 'monospace'; },
  beatsToSec: function (b) { return (b * 60) / ((HX.S.session && HX.S.session.tempo) || 120); },
  secToBeats: function (s) { return (s * ((HX.S.session && HX.S.session.tempo) || 120)) / 60; },
  beatsToSamples: function (b) { return Math.round(((b * 60) / ((HX.S.session && HX.S.session.tempo) || 120)) * 48000); },
  pos: function () { return HX.T.beat || 0; },
  locate: function (b) { HX.T.beat = b; },
  modalOpen: function () { return false; },
  logs: [],
  toasts: [],
  commits: [],
  log: function (src, msg) { HX.logs.push([src, msg]); },
  toast: function (m) { HX.toasts.push(String(m)); },
  on: function (ev, fn) { (_listeners[ev] = _listeners[ev] || []).push(fn); },
  emit: function (ev, d) { (_listeners[ev] || []).forEach(function (f) { f(d); }); },
  allTracks: function () { return HX.S.session.tracks || []; },
  track: function (id) { return (HX.S.session.tracks || []).find(function (t) { return t.id === id; }) || null; },
  findClip: function (id) {
    var trks = HX.S.session.tracks || [];
    for (var i = 0; i < trks.length; i++) {
      var cs = trks[i].clips || [];
      for (var j = 0; j < cs.length; j++) if (cs[j].id === id) return { track: trks[i], clip: cs[j] };
    }
    return null;
  },
  select: function (tid, cid) { HX.S.ui.trackId = tid; HX.S.ui.clipId = cid || null; },
  live: function (op, v) { HX._live = (HX._live || []); HX._live.push([op, v]); },
  edit: function (op, v, label) { HX._edits = (HX._edits || []); HX._edits.push([op, v, label]); },
  commit: async function (label, ops) {
    HX.commits.push({ label: label, ops: ops });
    for (var i = 0; i < ops.length; i++) {
      var o = ops[i];
      var hd = HX.opHandlers[o.param];
      if (hd && hd.apply) hd.apply(o, o.after);
      if (hd && hd.send) await hd.send(o, o.after);
      else if (hd && hd.call && HX.mcp.connected) {
        var c = hd.call(o, o.after);
        if (c) await HX.mcp.call(c.tool, c.args);
      }
    }
    HX.emit('edit', { label: label, ops: ops });
  },
  h: function (sel, attrs) {
    var m = String(sel || 'div').match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    var el = new El((m && m[1]) || 'div');
    if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, function (_, t, n) { if (t === '.') el.classList.add(n); else el.id = n; });
    for (var k in (attrs || {})) {
      var v = attrs[k];
      if (v == null || v === false) continue;
      if (k === 'text') el.textContent = String(v);
      else if (k === 'hidden') el.hidden = !!v;
      else if (k === 'disabled') el.disabled = !!v;
      else if (k === 'checked') el.checked = !!v;
      else if (k === 'value') el.value = String(v);
      else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
      else if (k.indexOf('on') === 0 && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v);
    }
    var kids = Array.prototype.slice.call(arguments, 2);
    for (var i = 0; i < kids.length; i++) el.append(kids[i]);
    return el;
  },
};
"""
    chunks = [dom_preamble]
    for fn in files:
        chunks.append((JS / fn).read_text(encoding="utf-8"))
    chunks.append(
        "(async function () {\n"
        + body
        + "\n})().catch(function (e) { console.error(e && e.stack ? e.stack : e); process.exit(1); });"
    )
    with tempfile.TemporaryDirectory(prefix="hx-v140-") as td:
        script_path = Path(td) / "test.js"
        script_path.write_text("\n;\n".join(chunks), encoding="utf-8")
        proc = subprocess.run([node, str(script_path)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
    case.assertEqual(proc.returncode, 0, f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


class TestV140RacksAndMacros(unittest.TestCase):
    def test_parallel_racks_060_calls_and_legacy_honesty_notice(self) -> None:
        res = _run_node(self, ["racks.js"], r"""
const t = { id: 't1', name: 'Lead', kind: 'audio', real: true, devices: [] };
HX.S.session.tracks = [t];

// 1. Legacy <0.6.0 engine (no rack_add_chain): shows honest notice, disables add, does not fire empty rack_create
HX.mcp.connected = true;
HX.mcp.tools = ['rack_create'];
HX.mcp.calls = [];
const legacyCard = HX.racks.renderPanel(t);
const legacyNotice = findAll(legacyCard, (e) => e.classList.contains('rack-engine-notice'))[0];
const legacyAddBtn = findAll(legacyCard, (e) => e.tagName === 'button' && /Chain/i.test(e.textContent))[0];

// 2. Engine 0.6.0: parallel rack chain CRUD, zones, chain selector, save/load preset
HX.mcp.tools = ['rack_add_chain', 'rack_remove_chain', 'rack_set_chain', 'rack_set_chain_selector', 'rack_save_preset', 'rack_load_preset'];
HX.mcp.calls = [];
HX.mcp._handler = (tool, args) => {
  if (tool === 'rack_add_chain') return { chainId: 'ch-' + (HX.mcp.calls.length), ok: true };
  return { ok: true };
};
const ch = await HX.racks.addChain(t, 'Dry');
await HX.racks.setGainDb(t, ch.id, -3);
await HX.racks.setPan(t, ch.id, -0.25);
await HX.racks.setChainZone(t, ch.id, { chainLo: 10, chainHi: 64, chainFadeLo: 8, keyLo: 36, keyHi: 84, velLo: 20, velHi: 120 });
await HX.racks.setChainSelector(t, 42);
await HX.racks.savePreset(t, 'Trance Stack');
await HX.racks.loadPreset(t, 'Trance Stack');
await HX.racks.removeChain(t, ch.id);

console.log(JSON.stringify({
  legacyNotice: legacyNotice ? legacyNotice.textContent : '',
  legacyAddDisabled: legacyAddBtn ? !!legacyAddBtn.disabled : null,
  toolsCalled: HX.mcp.calls.map((c) => c.tool),
  addArgs: HX.mcp.calls.find((c) => c.tool === 'rack_add_chain').args,
  gainArgs: HX.mcp.calls.find((c) => c.tool === 'rack_set_chain' && c.args.gain_db != null).args,
  zoneArgs: HX.mcp.calls.find((c) => c.tool === 'rack_set_chain' && c.args.chain_lo != null).args,
  selArgs: HX.mcp.calls.find((c) => c.tool === 'rack_set_chain_selector').args,
  saveArgs: HX.mcp.calls.find((c) => c.tool === 'rack_save_preset').args,
  loadArgs: HX.mcp.calls.find((c) => c.tool === 'rack_load_preset').args,
}));
""")
        self.assertIn("Requires Engine 0.6.0+", res["legacyNotice"])
        self.assertTrue(res["legacyAddDisabled"])
        for tool in ("rack_add_chain", "rack_set_chain", "rack_set_chain_selector", "rack_save_preset", "rack_load_preset", "rack_remove_chain"):
            self.assertIn(tool, res["toolsCalled"])
        self.assertNotIn("track_id", res["addArgs"])
        self.assertNotIn("chain_id", res["addArgs"])
        self.assertIn("rack_id", res["addArgs"])
        self.assertEqual(res["gainArgs"]["gain_db"], -3)
        self.assertNotIn("track_id", res["gainArgs"])
        self.assertEqual(res["zoneArgs"]["chain_lo"], 10)
        self.assertEqual(res["zoneArgs"]["chain_hi"], 64)
        self.assertEqual(res["zoneArgs"]["fade_lo"], 8)
        self.assertEqual(res["selArgs"]["selector"], 42)
        self.assertNotIn("track_id", res["saveArgs"])
        self.assertNotIn("name", res["loadArgs"])
        self.assertIn("path", res["loadArgs"])

    def test_16_macro_bank_mapping_variations_and_randomize(self) -> None:
        res = _run_node(self, ["racks.js"], r"""
const t = {
  id: 't1', name: 'Bass', kind: 'midi', real: true,
  devices: [{ name: 'HypnoMix Synth', real: true, index: 0, params: [{ n: 'Filter Cutoff', v: 1200, min: 40, max: 18000, realIndex: 4 }] }],
};
HX.S.session.tracks = [t];
HX.mcp.connected = true;
HX.mcp.tools = ['macro_list', 'macro_set', 'macro_map', 'macro_unmap', 'macro_variation_save', 'macro_variation_recall', 'macro_variation_delete', 'macro_variation_list', 'macro_randomize'];
HX.mcp.calls = [];
HX.mcp._handler = (tool) => {
  if (tool === 'macro_randomize') return { values: [0.2, 0.8, 0.5, 0.1, 0.9, 0.4, 0.3, 0.7] };
  return { ok: true };
};

const M = HX.macros;
M.setVisibleCount(t, 16);
const count16 = M.ensure(t).visibleCount;
M.setVisibleCount(t, 1);
const count1 = M.ensure(t).visibleCount;
M.setVisibleCount(t, 8);

await M.setValue(t, 0, 0.75);
const mapped = await M.map(t, 0, { pluginIndex: 0, parameterIndex: 4, label: 'Filter Cutoff', min: 100, max: 8000, curve: 'log', invert: true });
await M.saveVariation(t, 'Drop A');
await M.randomize(t);
await M.recallVariation(t, 'Drop A');
await M.deleteVariation(t, 'Drop A');
await M.unmap(t, 0, mapped.mappingId);

const panel = M.renderPanel(t);
const knobs = findAll(panel, (e) => e.classList.contains('macro-knob') || e.getAttribute('data-macro-idx') != null || e.getAttribute('data-macro-index') != null);

console.log(JSON.stringify({
  count16,
  count1,
  knobCount: knobs.length,
  tools: HX.mcp.calls.map((c) => c.tool),
  mapArgs: HX.mcp.calls.find((c) => c.tool === 'macro_map').args,
}));
""")
        self.assertEqual(res["count16"], 16)
        self.assertEqual(res["count1"], 1)
        self.assertGreaterEqual(res["knobCount"], 8)
        for expected in ("macro_set", "macro_map", "macro_variation_save", "macro_randomize", "macro_variation_recall", "macro_variation_delete", "macro_unmap"):
            self.assertIn(expected, res["tools"])
        self.assertEqual(res["mapArgs"]["curve"], "log")
        self.assertGreater(res["mapArgs"]["min"], res["mapArgs"]["max"])  # inverted mapping swaps min > max for Engine 0.6.0


class TestV140RealTimeModulators(unittest.TestCase):
    def test_lfo_env_shaper_cross_track_and_legacy_badge(self) -> None:
        res = _run_node(self, ["auto_shapes_lfo.js"], r"""
const t1 = {
  id: 't1', name: 'Lead', kind: 'audio', real: true,
  meter: { l: -12, r: -10, rms: -11 },
  devices: [{ name: 'HypnoMix Filter', real: true, index: 0, params: [{ n: 'Cutoff', v: 1000, min: 40, max: 18000, realIndex: 1 }] }],
};
const t2 = {
  id: 't2', name: 'Pad', kind: 'audio', real: true,
  devices: [{ name: 'HypnoMix Delay', real: true, index: 0, params: [{ n: 'Feedback', v: 40, min: 0, max: 95, realIndex: 3 }] }],
};
HX.S.session.tracks = [t1, t2];

// 1. Legacy <0.6.0 engine detection
HX.mcp.connected = true;
HX.mcp.tools = ['automation_write'];
const legacyFlag = HX.lfo.isLegacyEngine();

// 2. Engine 0.6.0 real-time modulators (LFO, Env Follower, MSEG Shaper) + cross-track mapping
HX.mcp.tools = ['mod_list', 'mod_add', 'mod_set', 'mod_remove', 'mod_map', 'mod_unmap'];
HX.mcp.calls = [];
HX.mcp._handler = (tool) => {
  if (tool === 'mod_add') return { modId: 'm-eng-' + HX.mcp.calls.length, ok: true };
  return { ok: true };
};

const mLfo = HX.lfo.add('t1', { mode: 'lfo', shape: 'sine', rateHz: 2.5, depth: 0.6, smooth: 0.15 });
const mEnv = HX.lfo.add('t1', { mode: 'env', attackMs: 8, releaseMs: 120, gain: 1.5, sensitivity: 0.8 });
const mShp = HX.lfo.add('t1', { mode: 'shaper', points: [{ x: 0, y: 0 }, { x: 0.5, y: 1 }, { x: 1, y: 0 }] });

const crossList = HX.lfo.mappableParamsAllTracks(t1);
const mp = await HX.lfo.mapTarget('t1', mLfo.id, 'track:t2:plugin:0:3', { depth: 0.6 });
HX.lfo.update('t1', mLfo.id, { depth: 0.8, smooth: 0.2 });
await HX.lfo.unmapTarget('t1', mLfo.id, mp.mappingId);
HX.lfo.remove('t1', mShp.id);
await new Promise((r) => setTimeout(r, 15));

const shaperMid = HX.lfo.evalShaper(mShp.points, 0.5);
const envPreview = HX.lfo.samplePreview(mEnv, 8, 0.5, 120, t1);

console.log(JSON.stringify({
  legacyFlag,
  legacyNotice: HX.lfo.LEGACY_MOD_NOTICE,
  tools: HX.mcp.calls.map((c) => c.tool),
  mapArgs: HX.mcp.calls.find((c) => c.tool === 'mod_map').args,
  crossTracksCount: crossList.length,
  hasCrossTrackTarget: crossList.some((p) => String(p.value || '').indexOf('track:t2:') === 0),
  shaperMid,
  envMax: Math.max(...envPreview),
}));
""")
        self.assertTrue(res["legacyFlag"])
        self.assertIn("Engine 0.6.0", res["legacyNotice"])
        for tool in ("mod_add", "mod_map", "mod_set", "mod_unmap", "mod_remove"):
            self.assertIn(tool, res["tools"])
        self.assertEqual(res["mapArgs"]["target_track_id"], "t2")
        self.assertTrue(res["hasCrossTrackTarget"])
        self.assertAlmostEqual(res["shaperMid"], 1.0, places=3)
        self.assertGreater(res["envMax"], 0.1)


class TestV140StockVisualizersAndCatalog(unittest.TestCase):
    def test_daw_plugins_catalog_has_all_10_lv2_and_8_midi_fx(self) -> None:
        lv2_names = [
            "HypnoMix Delay", "HypnoMix EQ Eight", "HypnoMix Tuner", "HypnoMix Convolution Reverb",
            "HypnoMix Shifter", "HypnoMix Auto Pan", "HypnoMix Drum Buss", "HypnoMix Looper",
            "HypnoMix Synth", "HypnoMix Vocoder",
        ]
        for nm in lv2_names:
            self.assertIn(nm, daw_plugins.STOCK, nm)
            info = daw_plugins.stock_info(nm)
            self.assertIsNotNone(info, nm)
            self.assertTrue(info["uniqueId"].startswith("urn:hypnomix:"), info)
            self.assertTrue(info["description"], nm)
        midi_fx_names = [
            "HypnoMix MIDI Velocity", "HypnoMix MIDI Note Length", "HypnoMix MIDI Pitch", "HypnoMix MIDI Random",
            "HypnoMix MIDI Echo", "HypnoMix MIDI CC Control", "HypnoMix MIDI MPE Control", "HypnoMix MIDI Microtuner",
        ]
        for nm in midi_fx_names:
            self.assertIn(nm, daw_plugins.STOCK, nm)
            info = daw_plugins.stock_info(nm)
            self.assertIsNotNone(info, nm)
            self.assertTrue(info["script"].endswith(".lua"), info)
            self.assertEqual(info["category"], "MIDI Effects")

    def test_eq8_vs_legacy_ace_eq_and_all_10_visualizers_and_vectorscope(self) -> None:
        res = _run_node(self, ["stock_visualizers.js"], r"""
const t = { id: 't1', name: 'Mix', kind: 'audio', real: true, meter: { l: -90, r: -90, pk: -90, corr: 0 } };
HX.S.session.tracks = [t];
HX.mcp.connected = true;
HX.mcp.tools = ['plugin_set_file', 'plugin_set_parameter_by_control_value'];
HX.mcp.calls = [];

// 1. Legacy mono a-eq.lv2 disables Stereo/L/R/M/S mode switch & Solo with upgrade tooltip
const legacyEq = {
  name: 'ACE EQ', uid: 'urn:ardour:a-eq', real: true, index: 0, on: true,
  params: [
    { n: 'Freq 1', v: 120, min: 20, max: 20000, realIndex: 0 },
    { n: 'Gain 1', v: 0, min: -18, max: 18, realIndex: 1 },
  ],
};
const hostLegacy = new El('div');
HX.stockVis.mount(hostLegacy, t, legacyEq);
const legacyModeBtn = findAll(hostLegacy, (e) => e.classList.contains('sv-eq-mode'))[0];

// 2. Real hx-eq8 enables L/R, M/S, 2x OS, Solo and wires directly to ports
const eq8 = {
  name: 'HypnoMix EQ Eight', uid: 'urn:hypnomix:eq8', real: true, index: 1, on: true,
  params: [
    { n: 'Channel Mode', symbol: 'channel_mode', v: 0, min: 0, max: 2, realIndex: 0 },
    { n: 'Scale', symbol: 'scale', v: 1, min: 0, max: 2, realIndex: 1 },
    { n: 'Adaptive Q', symbol: 'adaptive_q', v: 0, min: 0, max: 1, realIndex: 2 },
    { n: 'Oversample', symbol: 'oversample', v: 0, min: 0, max: 1, realIndex: 3 },
    { n: 'Solo Band', symbol: 'solo_band', v: 0, min: 0, max: 8, realIndex: 4 },
    { n: 'B1 Freq', symbol: 'b1_freq', v: 80, min: 20, max: 20000, realIndex: 5 },
    { n: 'B1 Gain', symbol: 'b1_gain', v: 0, min: -18, max: 18, realIndex: 6 },
    { n: 'B1 Q', symbol: 'b1_q', v: 1, min: 0.1, max: 18, realIndex: 7 },
    { n: 'B1 Type', symbol: 'b1_type', v: 0, min: 0, max: 7, realIndex: 8 },
    { n: 'B1 On', symbol: 'b1_on', v: 1, min: 0, max: 1, realIndex: 9 },
  ],
};
const hostEq8 = new El('div');
HX.stockVis.mount(hostEq8, t, eq8);
const eq8ModeBtn = findAll(hostEq8, (e) => e.classList.contains('sv-eq-mode'))[0];

// 3. Classify & mount all 10 new C LV2 devices
const specs = [
  ['HypnoMix EQ Eight', 'urn:hypnomix:eq8'],
  ['HypnoMix Delay', 'urn:hypnomix:delay'],
  ['HypnoMix Tuner', 'urn:hypnomix:tuner'],
  ['HypnoMix Convolution Reverb', 'urn:hypnomix:conv'],
  ['HypnoMix Shifter', 'urn:hypnomix:shifter'],
  ['HypnoMix Auto Pan', 'urn:hypnomix:autopan'],
  ['HypnoMix Drum Buss', 'urn:hypnomix:drumbuss'],
  ['HypnoMix Looper', 'urn:hypnomix:looper'],
  ['HypnoMix Synth', 'urn:hypnomix:synth'],
  ['HypnoMix Vocoder', 'urn:hypnomix:vocoder'],
];
const mountedKinds = {};
specs.forEach(([name, uid], i) => {
  const dev = { name, uid, real: true, index: i, on: true, params: [{ n: 'Mix', v: 50, min: 0, max: 100 }] };
  const host = new El('div');
  const inst = HX.stockVis.mount(host, t, dev);
  mountedKinds[uid] = { kind: HX.stockVis.classify(dev), mounted: !!inst };
  if (inst && inst.cleanup) inst.cleanup();
});

// 4. Utility Vectorscope: when silent (meter -90 dB), must NOT draw fake active Lissajous dots
const utilDev = { name: 'Utility', uid: 'urn:hypnomix:utility', on: true, params: [{ n: 'Width', v: 100, min: 0, max: 200 }, { n: 'Gain', v: 0, min: -24, max: 24 }] };
const hostUtil = new El('div');
const utilInst = HX.stockVis.mount(hostUtil, t, utilDev);
const utilCanvas = findAll(hostUtil, (e) => e.tagName === 'canvas')[0];
const opsSilent = (utilCanvas._ctxOps || []).length;
HX.T.playing = true;
t.meter = { l: -8, r: -10, pk: -8, corr: 0.85 };
utilCanvas._ctxOps = [];
utilInst.sync();
const opsActive = (utilCanvas._ctxOps || []).length;

console.log(JSON.stringify({
  isLegacyAce: HX.stockVis.isLegacyMonoAceEq(legacyEq),
  isEq8Legacy: HX.stockVis.isLegacyMonoAceEq(eq8),
  legacyMsDisabled: legacyModeBtn ? !!legacyModeBtn.disabled : null,
  legacyMsTitle: legacyModeBtn ? legacyModeBtn.getAttribute('title') : '',
  eq8MsDisabled: eq8ModeBtn ? !!eq8ModeBtn.disabled : null,
  mountedKinds,
  opsSilent,
  opsActive,
}));
""")
        self.assertTrue(res["isLegacyAce"])
        self.assertFalse(res["isEq8Legacy"])
        self.assertTrue(res["legacyMsDisabled"])
        self.assertIn("hx-eq8", res["legacyMsTitle"])
        self.assertFalse(res["eq8MsDisabled"])
        self.assertEqual(len(res["mountedKinds"]), 10)
        for uid, info in res["mountedKinds"].items():
            self.assertTrue(info["mounted"], uid)
        self.assertGreater(res["opsActive"], res["opsSilent"])


class TestV140SamplerDrumRackSliceAndMidiFx(unittest.TestCase):
    def test_64_zone_sampler_serialization_and_upgraded_simpler_ports(self) -> None:
        res = _run_node(self, ["sampler_ui.js"], r"""
const t = { id: 't1', name: 'Keys', kind: 'midi', real: true, devices: [] };
const samp = { name: 'HypnoMix Sampler', uid: 'urn:hypnomix:sampler', real: true, index: 0, params: [{ n: 'Start', v: 0, min: 0, max: 1 }, { n: 'End', v: 1, min: 0, max: 1 }, { n: 'Loop', v: 0, min: 0, max: 1 }] };
const simp = {
  name: 'HypnoMix Simpler', uid: 'urn:hypnomix:simpler', real: true, index: 1,
  params: [
    { n: 'Mode', v: 0, min: 0, max: 2, realIndex: 0 },
    { n: 'Start', v: 0, min: 0, max: 1, realIndex: 1 },
    { n: 'End', v: 1, min: 0, max: 1, realIndex: 2 },
    { n: 'Loop', v: 0, min: 0, max: 1, realIndex: 3 },
    { n: 'Slice Count', v: 8, min: 2, max: 64, realIndex: 4 },
    { n: 'Slice Base Note', v: 36, min: 0, max: 127, realIndex: 5 },
    { n: 'Transpose', symbol: 'transpose', v: 0, min: -48, max: 48, realIndex: 22 },
    { n: 'Detune', symbol: 'detune', v: 0, min: -50, max: 50, realIndex: 23 },
    { n: 'Vel > Vol', symbol: 'vel_vol', v: 35, min: 0, max: 100, realIndex: 24 },
    { n: 'Filter Drive', symbol: 'filter_drive', v: 0, min: 0, max: 24, realIndex: 25 },
    { n: 'LFO Rate', symbol: 'lfo_rate', v: 2, min: 0.05, max: 30, realIndex: 26 },
    { n: 'LFO Depth', symbol: 'lfo_depth', v: 0, min: 0, max: 1, realIndex: 27 },
    { n: 'LFO Target', symbol: 'lfo_target', v: 0, min: 0, max: 3, realIndex: 28 },
    { n: 'Pitch Env Amount', symbol: 'pitch_env_amt', v: 0, min: -48, max: 48, realIndex: 29 },
    { n: 'Pitch Env Decay', symbol: 'pitch_env_decay', v: 0.1, min: 0.005, max: 5, realIndex: 30 },
    { n: 'One-Shot Fade In', symbol: 'oneshot_fade_in', v: 0, min: 0, max: 5, realIndex: 31 },
    { n: 'One-Shot Fade Out', symbol: 'oneshot_fade_out', v: 0.02, min: 0, max: 5, realIndex: 32 },
    { n: 'Snap Zero-Cross', symbol: 'snap', v: 0, min: 0, max: 1, realIndex: 33 },
  ],
};
t.devices = [samp, simp];
HX.S.session.tracks = [t];
HX.mcp.connected = true;
HX.mcp.tools = ['plugin_get_files', 'plugin_set_property'];
HX.mcp.calls = [];

await HX.samplerUI.addZone(t, samp, { path: '/samples/kick.wav', loKey: 36, hiKey: 36, rootKey: 36, loVel: 1, hiVel: 127, rrGroup: 1, rrIdx: 0, gainDb: -1.5, pan: 0, tuneCents: 15, start: 0, end: 1, loop: 0 });
const setCall = HX.mcp.calls.find((c) => c.tool === 'plugin_set_property');
const parsed = HX.samplerUI.parseZones(setCall.args.value);

const simpBody = new El('div');
HX.samplerUI.decorate(t, simp, simpBody);
const extControls = findAll(simpBody, (e) => e.getAttribute && e.getAttribute('data-simpler-port') != null);

console.log(JSON.stringify({
  uri: setCall.args.propertyUri,
  valueType: setCall.args.valueType,
  serializedFields: setCall.args.value.split('|').length,
  parsed: parsed[0],
  extPortCount: extControls.length,
  extPorts: extControls.map((e) => e.getAttribute('data-simpler-port')),
}));
""")
        self.assertEqual(res["uri"], "urn:hypnomix:sampler:zones")
        self.assertEqual(res["valueType"], "string")
        self.assertEqual(res["serializedFields"], 14)
        self.assertEqual(res["parsed"]["path"], "/samples/kick.wav")
        self.assertEqual(res["parsed"]["loKey"], 36)
        self.assertEqual(res["parsed"]["rrGroup"], 1)
        self.assertAlmostEqual(res["parsed"]["gainDb"], -1.5, places=2)
        self.assertEqual(res["extPortCount"], 12)
        self.assertIn("transpose", res["extPorts"])
        self.assertIn("snap", res["extPorts"])

    def test_128_pad_drum_rack_choke_sampler_sync_extract_and_slice_to_drum_rack(self) -> None:
        res = _run_node(self, ["sampler_ui.js", "drum_rack.js", "slice_midi.js"], r"""
HX.mcp.connected = true;
HX.mcp.tools = [
  'midi_note_preview', 'plugin_set_property', 'plugin_get_property', 'tracks_add', 'track_rename',
  'midi_note_import_json_to_new_region_samples', 'plugin_add_by_unique_id', 'plugin_set_file', 'plugin_set_parameter_by_control_value',
];
HX.mcp._handler = (tool) => {
  if (tool === 'tracks_add') return { id: 'trk-new-' + HX.mcp.calls.length };
  if (tool === 'midi_note_import_json_to_new_region_samples') return { regionId: 'reg-new-1' };
  if (tool === 'plugin_add_by_unique_id') return { pluginIndex: 0 };
  return { ok: true };
};

const samplerDev = { name: 'HypnoMix Sampler', uid: 'urn:hypnomix:sampler', real: true, index: 0, zones: [] };
const drumTrack = {
  id: 't-dr', name: 'Drums', kind: 'midi', real: true, devices: [samplerDev],
  clips: [{ id: 'c-dr', name: 'Beat', kind: 'midi', start: 0, len: 4, notes: [
    { noteId: 'n1', t: 0, len: 0.25, pitch: 36, vel: 110, channel: 10 },
    { noteId: 'n2', t: 1, len: 0.25, pitch: 42, vel: 90, channel: 10 },
  ] }],
};
const audClip = { id: 'c-aud', name: 'Break', kind: 'audio', start: 0, len: 4, path: '/samples/break.wav', sourcePath: '/samples/break.wav' };
const audTrack = { id: 't-aud', name: 'Loop', kind: 'audio', real: true, clips: [audClip], devices: [] };
HX.S.session.tracks = [drumTrack, audTrack];

// 1. 8 banks x 16 pads = 128 pads
const grid = HX.drumRack.buildGrid(drumTrack);
const bankBtns = findAll(grid, (e) => e.classList.contains('dr-bank-btn'));
HX.drumRack.setBank('t-dr', 7);
const gridB8 = HX.drumRack.buildGrid(drumTrack);
const b8Notes = findAll(gridB8, (e) => e.classList.contains('dr-pad')).map((p) => Number(p.getAttribute('data-note'))).sort((a, b) => a - b);

// 2. Per-pad Gain/Pan/Tune/Choke/Mute synced to hx-sampler zone property
HX.mcp.calls = [];
HX.drumRack.setPadParam(drumTrack, 42, { chokeGroup: 1, gainDb: -2, pan: 0.3, tuneCents: 50, path: '/samples/hat.wav' });
HX.drumRack.toggleMute('t-dr', 42, drumTrack);
const zonePropCalls = HX.mcp.calls.filter((c) => c.tool === 'plugin_set_property');

// 3. Extract Pad to Track
HX.mcp.calls = [];
const extracted = await HX.drumRack.extractPadToTrack(drumTrack, 36);

// 4. Slice to MIDI Track (attaches hx-simpler) & Slice to Drum Rack (attaches hx-sampler zones)
HX.mcp.calls = [];
const slicedSimpler = await HX.sliceMidi.sliceClip(audTrack, audClip, 'transients');
const simplerCalls = HX.mcp.calls.map((c) => c.tool);
HX.mcp.calls = [];
const slicedDrumRack = await HX.sliceMidi.sliceToDrumRack(audTrack, audClip, 'transients');
const drumRackCalls = HX.mcp.calls.map((c) => c.tool);

console.log(JSON.stringify({
  totalPads: HX.drumRack.TOTAL_PADS,
  bankCount: HX.drumRack.PAD_BANKS.length,
  bankBtnCount: bankBtns.length,
  b8Min: b8Notes[0],
  b8Max: b8Notes[b8Notes.length - 1],
  zonePropCallCount: zonePropCalls.length,
  lastZoneVal: zonePropCalls[zonePropCalls.length - 1].args.value,
  extractedDevUid: extracted.devices[0].uid,
  extractedNoteCount: extracted.clips[0].notes.length,
  slicedSimplerDevUid: slicedSimpler.devices[0].uid,
  slicedDrumRackDevUid: slicedDrumRack.devices[0].uid,
  slicedDrumRackZoneCount: slicedDrumRack.devices[0].zones.length,
  simplerCalls,
  drumRackCalls,
}));
""")
        self.assertEqual(res["totalPads"], 128)
        self.assertEqual(res["bankCount"], 8)
        self.assertEqual(res["bankBtnCount"], 9)  # GM + B1..B8
        self.assertEqual((res["b8Min"], res["b8Max"]), (112, 127))
        self.assertGreaterEqual(res["zonePropCallCount"], 2)
        self.assertIn("-60", res["lastZoneVal"])  # muted pad wrote -60 dB to hx-sampler zone
        self.assertEqual(res["extractedDevUid"], "urn:hypnomix:simpler")
        self.assertEqual(res["extractedNoteCount"], 1)
        self.assertEqual(res["slicedSimplerDevUid"], "urn:hypnomix:simpler")
        self.assertEqual(res["slicedDrumRackDevUid"], "urn:hypnomix:sampler")
        self.assertGreater(res["slicedDrumRackZoneCount"], 0)
        self.assertIn("plugin_add_by_unique_id", res["simplerCalls"])
        self.assertIn("plugin_set_property", res["simplerCalls"])
        self.assertIn("plugin_set_property", res["drumRackCalls"])

    def test_realtime_midi_fx_pre_instrument_insert(self) -> None:
        res = _run_node(self, ["midi_fx.js"], r"""
const t = {
  id: 't1', name: 'Synth', kind: 'midi', real: true,
  devices: [{ name: 'HypnoMix Synth', uid: 'urn:hypnomix:synth', isInstrument: true, index: 0 }],
  clips: [],
};
HX.S.session.tracks = [t];
HX.mcp.connected = true;
HX.mcp.tools = ['plugin_add_by_unique_id', 'plugin_add_by_plugin_id'];
HX.mcp.calls = [];
HX.mcp._handler = () => ({ pluginIndex: 0 });

const inserted = await HX.midiFx.addRealtimeEffect(t, 'midi_echo');
console.log(JSON.stringify({
  realtimeCatalogCount: HX.midiFx.REALTIME_CATALOG.length,
  call: HX.mcp.calls[0],
  firstDeviceScript: t.devices[0].script,
  secondDeviceName: t.devices[1].name,
  insertedRealtime: inserted.realtime,
}));
""")
        self.assertEqual(res["realtimeCatalogCount"], 12)
        self.assertEqual(res["call"]["tool"], "plugin_add_by_unique_id")
        self.assertEqual(res["call"]["args"]["uniqueId"], "hx_midi_echo.lua")
        self.assertEqual(res["call"]["args"]["position"], 0)  # placed BEFORE instrument
        self.assertEqual(res["firstDeviceScript"], "hx_midi_echo.lua")
        self.assertEqual(res["secondDeviceName"], "HypnoMix Synth")
        self.assertTrue(res["insertedRealtime"])


class TestV140WarpClipEnvelopesAndAutomation(unittest.TestCase):
    def test_transients_beats_to_seconds_and_clip_transpose_pitch(self) -> None:
        res = _run_node(self, ["devices.js"], r"""
const c = { id: 'r1', name: 'Vox', kind: 'audio', real: true, start: 4, len: 8 };
const anchors = HX._clipBeatsToWarpAnchors(c, [0, 2, 4]);
console.log(JSON.stringify({ anchors }));
""")
        # At 120 BPM (0.5 s/beat), start=4 beats=2.0 s; clip beats [0,2,4] -> source_time [0,1,2], timeline_time [2,3,4]
        self.assertEqual(
            res["anchors"],
            [
                {"source_time": 0.0, "timeline_time": 2.0},
                {"source_time": 1.0, "timeline_time": 3.0},
                {"source_time": 2.0, "timeline_time": 4.0},
            ],
        )
        # Ensure mock-only clip tune stub is removed from devices.js
        dev_src = (JS / "devices.js").read_text(encoding="utf-8")
        self.assertNotIn("hypnomix tune --clip", dev_src)
        self.assertIn("region_set_pitch", dev_src)
        self.assertIn("region_detect_transients", dev_src)

    def test_warp_060_six_modes_complex_pro_beats_seg_bpm_and_warp_from_here(self) -> None:
        res = _run_node(self, ["warp.js", "warpctl.js", "warp_ui.js"], r"""
const c = { id: 'r1', name: 'Vox', kind: 'audio', real: true, start: 0, len: 8, warped: true, warpEngine: 'live' };
const t = { id: 't1', name: 'Audio', kind: 'audio', real: true, clips: [c] };
HX.S.session.tracks = [t];
HX.mcp.connected = true;
HX.mcp.tools = ['region_get_warp', 'region_set_warp', 'region_clear_warp', 'region_set_follow_tempo', 'region_set_warp_mode', 'region_set_pitch', 'region_detect_transients'];
HX.mcp._handler = (tool) => {
  if (tool === 'region_detect_transients') return { beats: [2.1, 4.05, 6.1] };
  return { ok: true, regionId: 'r1' };
};

const modeMap = {};
HX.warp.WARP_MODES.forEach((m) => { modeMap[m] = HX.warpctl.engineMode(m); });

HX.mcp.calls = [];
await HX.warp.setMode(c, 'Complex Pro');
await HX.warp.setComplexProParams(c, { formants: 72, envelope: 140 });
const cproCall = HX.mcp.calls.find((x) => x.tool === 'region_set_warp' && x.args.formants === 72);

HX.mcp.calls = [];
await HX.warp.setMode(c, 'Beats');
await HX.warp.setBeatsParams(c, { preserve: '1/16', transientLoop: 'pingpong', transientEnvelope: 64 });
const beatsCall = HX.mcp.calls.find((x) => x.tool === 'region_set_warp' && x.args.preserve === '1/16');

HX.mcp.calls = [];
await HX.warp.setSegBpm(c, 138.5);
const segCall = HX.mcp.calls.find((x) => x.tool === 'region_set_follow_tempo');

HX.mcp.calls = [];
const wfhStraight = await HX.warp.warpFromHere(t, c, 2, { straight: true, segBpm: 120 });
const wfhTrans = await HX.warp.warpFromHere(t, c, 2, { straight: false });

console.log(JSON.stringify({
  is060: HX.warpctl.isEngine060(),
  modeMap,
  supportsFormants: HX.warp.modeSupportsFormants('complex_pro'),
  cproCall,
  beatsCall,
  segCall,
  wfhStraightCount: wfhStraight.markers.length,
  wfhTransCount: wfhTrans.markers.length,
}));
""")
        self.assertTrue(res["is060"])
        self.assertEqual(
            res["modeMap"],
            {"Beats": "beats", "Tones": "tones", "Texture": "texture", "Re-Pitch": "repitch", "Complex": "complex", "Complex Pro": "complex_pro"},
        )
        self.assertTrue(res["supportsFormants"])
        self.assertEqual(res["cproCall"]["args"]["mode"], "complex_pro")
        self.assertEqual(res["cproCall"]["args"]["formants"], 72)
        self.assertEqual(res["beatsCall"]["args"]["transient_loop"], "pingpong")
        self.assertEqual(res["beatsCall"]["args"]["transient_envelope"], 64)
        self.assertEqual(res["segCall"]["args"]["clip_bpm"], 138.5)
        self.assertGreaterEqual(res["wfhStraightCount"], 4)
        self.assertGreaterEqual(res["wfhTransCount"], 3)

    def test_clip_envelopes_gain_12db_vs_legacy_6db_and_nongain_automation(self) -> None:
        res = _run_node(self, ["clip_envelopes.js"], r"""
const c = { id: 'r1', name: 'Lead', kind: 'audio', real: true, start: 4, len: 4 };
const t = { id: 't1', name: 'Lead', kind: 'audio', real: true, clips: [c], devices: [{ name: 'Filter', index: 0, params: [{ n: 'Cutoff', min: 20, max: 20000, v: 1000, realIndex: 2 }] }] };
HX.S.session.tracks = [t];

// 1. Legacy <0.6.0 engine clamps +12 dB safely to 2.0 (+6 dB)
HX.mcp.connected = true;
HX.mcp.tools = ['region_set_envelope'];
HX.mcp.serverInfo = { version: '0.5.9' };
const ptsLegacy = HX.clipEnv.toEnginePoints({ linked: true, points: [{ beat: 0, value: 12 }] }, c);

// 2. Engine 0.6.0 allows full +12 dB (~3.981) + wires pan / transpose / dev:* envelopes
HX.mcp.tools = ['region_set_envelope', 'region_set_pitch', 'automation_write'];
HX.mcp.serverInfo = { version: '0.6.0' };
HX.mcp.calls = [];
const pts060 = HX.clipEnv.toEnginePoints({ linked: true, points: [{ beat: 0, value: 12 }] }, c);
await HX.clipEnv.commit(t, c, 'pan', { linked: true, lengthBeats: 4, points: [{ beat: 0, value: -1 }, { beat: 4, value: 1 }] });
await HX.clipEnv.commit(t, c, 'transpose', { linked: true, lengthBeats: 4, points: [{ beat: 0, value: 5 }] });
await HX.clipEnv.commit(t, c, 'dev:0:0', { linked: true, lengthBeats: 4, points: [{ beat: 0, value: 400 }, { beat: 4, value: 4000 }] });

console.log(JSON.stringify({
  legacyLinear: ptsLegacy[0][1],
  e060Linear: pts060[0][1],
  panBacked: HX.clipEnv.isEngineBacked('pan'),
  calls: HX.mcp.calls,
}));
""")
        self.assertAlmostEqual(res["legacyLinear"], 2.0, places=4)
        self.assertGreater(res["e060Linear"], 3.95)
        self.assertTrue(res["panBacked"])
        tools = [c["tool"] for c in res["calls"]]
        self.assertEqual(tools, ["automation_write", "region_set_pitch", "automation_write"])
        self.assertEqual(res["calls"][0]["args"]["control"], "pan_azimuth")
        self.assertEqual(res["calls"][1]["args"]["semitones"], 5)
        self.assertEqual(res["calls"][2]["args"]["control"], "plugin:0:2")

    def test_automation_lock_envelopes_clip_moved_and_editable_tempo_lane(self) -> None:
        res = _run_node(self, ["automation.js"], r"""
const t = { id: 't1', name: 'Vox', kind: 'audio', real: true, clips: [], devices: [], sends: [], faderDb: 0, pan: 0 };
HX.S.session.tracks = [t];
HX.mcp.connected = true;
HX.mcp.tools = ['automation_list', 'automation_get', 'automation_write', 'tempo_get_map', 'tempo_set_points'];
HX.mcp.calls = [];

HX.auto.ensureControl(t, 'gain');
HX.auto.data.t1.lanes.gain.points = [{ t: 2, v: -3 }, { t: 4, v: 0 }];
HX.auto.data.t1.lanes.gain.state = 'play';

// 1. Lock Envelopes ON blocks clip-moved shift
HX.S.ui.lockEnvelopes = true;
HX.emit('clip-moved', { trackId: 't1', oldStart: 4, newStart: 12, len: 4 });
const afterLocked = HX.auto.data.t1.lanes.gain.points.map((p) => p.t);

// 2. Lock Envelopes OFF shifts unlocked lane AND calls automation_write on engine
HX.S.ui.lockEnvelopes = false;
HX.emit('clip-moved', { trackId: 't1', oldStart: 4, newStart: 12, len: 4 });
const afterUnlocked = HX.auto.data.t1.lanes.gain.points.map((p) => p.t);
const autoWriteCalls = HX.mcp.calls.filter((c) => c.tool === 'automation_write');

// 3. Editable Arrangement Tempo Lane: add, ramp, move, remove -> tempo_set_points in one undo step
HX.mcp.calls = [];
HX.auto.tempo.points = [{ time: 0, bar: 1, beat: 1, bpm: 120, bpmEnd: 120, ramped: false }];
await HX.auto.addTempoPoint(16, 136);
await HX.auto.toggleTempoRamp(0);
await HX.auto.moveTempoPoint(1, 20, 140);
const ptsBeforeRemove = HX.auto.tempo.points.slice();
await HX.auto.removeTempoPoint(1);
const tempoCalls = HX.mcp.calls.filter((c) => c.tool === 'tempo_set_points');

console.log(JSON.stringify({
  afterLocked,
  afterUnlocked,
  autoWriteCount: autoWriteCalls.length,
  tempoCallCount: tempoCalls.length,
  ptsBeforeRemove,
  ptsAfterRemove: HX.auto.tempo.points,
  rampCallPoints: tempoCalls[1].args.points,
}));
""")
        self.assertEqual(res["afterLocked"], [2, 4])
        self.assertEqual(res["afterUnlocked"], [6, 8])
        self.assertEqual(res["autoWriteCount"], 1)
        self.assertEqual(res["tempoCallCount"], 4)
        self.assertEqual(len(res["ptsBeforeRemove"]), 2)
        self.assertEqual(res["ptsBeforeRemove"][1]["bpm"], 140)
        self.assertEqual(res["rampCallPoints"][0]["bpm_end"], 136)
        self.assertEqual(len(res["ptsAfterRemove"]), 1)


class TestV140LuaBpmAndTimeSignaturePolish(unittest.TestCase):
    def test_all_four_lua_rigs_support_20_to_999_bpm_and_turnaround_handles_beats_per_bar(self) -> None:
        for name in (
            "hypnomix_entrancer.lua",
            "hypnomix_turnaround.lua",
            "hypnomix_dubstep.lua",
            "hypnomix_genre.lua",
        ):
            src = (LUA / name).read_text(encoding="utf-8")
            self.assertIn("min = 20", src, name)
            self.assertIn("max = 999", src, name)
            self.assertIsNone(re.search(r"min\s*=\s*40.*max\s*=\s*240", src), name)
        turn = (LUA / "hypnomix_turnaround.lua").read_text(encoding="utf-8")
        self.assertIn("beats_per_bar", turn)


if __name__ == "__main__":
    unittest.main()
