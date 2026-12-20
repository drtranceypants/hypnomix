"""Regression tests for Wave 2 Fix C: cross-module HX.* seams, ReferenceError crashes,
Arrangement/Session copy/paste safety, keyboard shortcut & emulator collision guards,
Safari 15.6.1 drag-selection prefixing, and default metronome click gain.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from tests.test_arrange_session_copypaste import HARNESS as COPYPASTE_HARNESS
from tests.test_daw_emulator import _EMU_HARNESS_EXTRA
from tests.test_daw_shortcuts import _DOM_HARNESS as SHORTCUTS_HARNESS
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parents[1]
DAW = ROOT / "hypnomix" / "app" / "daw"
JS = DAW / "js"


def _run_node(case: unittest.TestCase, script: str, args: list[str] | None = None) -> dict:
    node = shutil.which("node")
    if not node:
        case.skipTest("node is not on PATH")
    proc = subprocess.run(
        [node, "-e", script, *(args or [])],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(30),
    )
    case.assertEqual(proc.returncode, 0, f"node failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


class DjPresetAutoReferenceErrorTest(unittest.TestCase):
    def test_all_ai_genre_auto_presets_apply_without_reference_error(self) -> None:
        script = r"""
const fs = require('fs');
const vm = require('vm');
const djPath = process.argv[1];

const noop = () => {};
function makeEl(tag) {
  const cls = new Set();
  return {
    nodeType: 1, tagName: String(tag || 'div').toUpperCase(),
    children: [], style: { setProperty: noop, removeProperty: noop }, attrs: {}, dataset: {},
    classList: { add: (...a) => a.forEach((c) => cls.add(c)), remove: (...a) => a.forEach((c) => cls.delete(c)), toggle: (c, f) => (f ? cls.add(c) : cls.delete(c)), contains: (c) => cls.has(c) },
    append(...xs) { this.children.push(...xs); },
    replaceChildren(...xs) { this.children = xs; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] ?? null; },
    addEventListener: noop, removeEventListener: noop,
    querySelector: () => null, querySelectorAll: () => [],
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 40 }),
    remove: noop,
  };
}
const document = {
  body: makeEl('body'),
  documentElement: makeEl('html'),
  createElement: makeEl,
  querySelector: () => null,
  querySelectorAll: () => [],
  getElementById: () => null,
  addEventListener: noop,
  removeEventListener: noop,
};
const HX = {
  S: { ui: { view: 'dj', trackId: 't1' }, session: { tempo: 128, tracks: [], returns: [], master: { id: 'm', name: 'Master', isMaster: true, devices: [] } } },
  T: { playing: false, rec: false },
  h: (spec, attrs, ...kids) => makeEl(spec),
  $: () => null,
  $$: () => [],
  on: noop,
  emit: noop,
  onFrame: noop,
  log: noop,
  toast: noop,
  info: noop,
  clamp: (v, a, b) => (v < a ? a : v > b ? b : v),
  allTracks: () => [],
  track: () => null,
  mcp: { connected: false, tools: [], has: () => false, call: async () => ({}) },
  prefs: { get: (_k, d) => d, set: noop },
};
const sandbox = {
  window: null, globalThis: null, HX, document,
  localStorage: { getItem: () => null, setItem: noop, removeItem: noop },
  performance: { now: () => 1000 },
  requestAnimationFrame: () => 0, cancelAnimationFrame: noop,
  setTimeout: () => 0, clearTimeout: noop, setInterval: () => 0, clearInterval: noop,
  Promise, Map, Set, Array, Object, Number, String, Math, JSON, Date, RegExp, Error, Float32Array, console,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(djPath, 'utf8'), sandbox, { filename: 'dj.js' });

const autoIds = Object.keys(HX.DJ_PRESET_AUTO || {});
const results = {};
for (const id of autoIds) {
  HX.applyDjPreset(id);
  results[id] = {
    bars: HX.djState.slowMoBars,
    speed: HX.djState.slowMoSpeed,
    slowMo: !!HX.djState.slowMo,
  };
}
console.log(JSON.stringify({ count: autoIds.length, results }));
"""
        res = _run_node(self, script, [str(JS / "dj.js")])
        self.assertGreaterEqual(res["count"], 8)
        for pid, info in res["results"].items():
            self.assertTrue(isinstance(info["speed"], int), pid)
            self.assertGreaterEqual(info["speed"], 0, pid)
            self.assertLessEqual(info["speed"], 100, pid)
            self.assertTrue(info["slowMo"], pid)


class GenSidebarAssistantAndSafariSelectTest(unittest.TestCase):
    def test_gen_sidebar_routes_refresh_shortcut_guard_and_safari_user_select(self) -> None:
        gs_src = (JS / "gen_sidebar.js").read_text(encoding="utf-8")
        self.assertNotIn("postJSON('/api/daw/remix/transform_existing_fx'", gs_src)
        self.assertIn("apiPost('/api/daw/remix/transform_existing_fx'", gs_src)
        self.assertNotIn("apiGet('/api/daw/sounds')", gs_src)
        self.assertIn("apiPost('/api/daw/sounds/list', {})", gs_src)

        as_src = (JS / "assistant.js").read_text(encoding="utf-8")
        self.assertIn("HX.refreshFromEngine = refreshFromEngine;", as_src)
        self.assertGreaterEqual(as_src.count("webkitUserSelect"), 6)

        cm_src = (JS / "cue_monitor.js").read_text(encoding="utf-8")
        self.assertIn("-webkit-user-select:none;user-select:none;", cm_src)

        script = r"""
const fs = require('fs');
const vm = require('vm');
const gsPath = process.argv[1];
const asPath = process.argv[2];

const noop = () => {};
const docListeners = {};
const fetched = [];
function makeEl(tag) {
  const cls = new Set();
  const el = {
    nodeType: 1, tagName: String(tag || 'div').toUpperCase(), id: '', hidden: false,
    isContentEditable: false, value: '', textContent: '', children: [], attrs: {}, dataset: {},
    style: { setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; } },
    classList: {
      add: (...a) => a.forEach((c) => cls.add(c)),
      remove: (...a) => a.forEach((c) => cls.delete(c)),
      toggle: (c, f) => (f === undefined ? (cls.has(c) ? (cls.delete(c), false) : (cls.add(c), true)) : (f ? (cls.add(c), true) : (cls.delete(c), false))),
      contains: (c) => cls.has(c),
    },
    append(...xs) { this.children.push(...xs); },
    replaceChildren(...xs) { this.children = xs; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] ?? null; },
    addEventListener: noop, removeEventListener: noop,
    querySelector: () => null, querySelectorAll: () => [],
    closest: () => null,
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 320, height: 320 }),
    remove: noop,
  };
  return el;
}
const appEl = makeEl('div'); appEl.id = 'app';
const panelEl = makeEl('aside'); panelEl.id = 'genSidebar';
const byId = { '#app': appEl, '#genSidebar': panelEl };
const document = {
  body: makeEl('body'),
  documentElement: makeEl('html'),
  activeElement: null,
  createElement: makeEl,
  querySelector: (s) => byId[s] || null,
  querySelectorAll: () => [],
  getElementById: (id) => byId['#' + id] || null,
  addEventListener(ev, fn) { (docListeners[ev] = docListeners[ev] || []).push(fn); },
  removeEventListener: noop,
};
let loadFromEngineCalls = 0;
const HX = {
  S: {
    ui: { view: 'arrange', trackId: 't1' },
    session: { name: 'Demo', tempo: 128, sampleRate: 48000, tracks: [{ id: 't1', name: 'Bass', kind: 'audio', devices: [], clips: [], real: true }], returns: [], master: null },
  },
  T: { playing: false, rec: false },
  h: (spec, attrs, ...kids) => makeEl(spec),
  $: (s) => byId[s] || null,
  $$: () => [],
  on: noop, emit: noop, onEnd: noop, log: noop, toast: noop, info: noop, esc: (s) => String(s),
  modalOpen: () => false,
  noEngineScreen: () => false,
  allTracks: () => HX.S.session.tracks,
  track: (id) => HX.S.session.tracks.find((t) => t.id === id) || null,
  loadFromEngine: async () => { loadFromEngineCalls++; },
  api: {
    inApp: true,
    get: async (u) => ({ ok: true, allowed: true, daw: 'hypnomix' }),
    post: async (u, b) => {
      fetched.push({ url: u, body: b });
      if (u === '/api/daw/remix/transform_existing_fx') {
        return {
          ok: true, genre_label: 'Dubstep',
          tracks_transformed: [{ track_id: 't1', track_name: 'Bass', inserts: [{ pluginId: 'p1', plugin_name: 'Filter' }] }],
        };
      }
      return { ok: true };
    },
  },
  mcp: {
    connected: true, tools: ['plugin_list_available', 'plugin_add_by_plugin_id'],
    has: () => true,
    call: async (name) => (name === 'plugin_list_available' ? { plugins: [{ name: 'Filter', pluginId: 'p1' }] } : { ok: true, pluginIndex: 0 }),
  },
  prefs: { get: (_k, d) => d, set: noop },
};
const sandbox = {
  window: null, globalThis: null, HX, document,
  localStorage: { getItem: () => null, setItem: noop, removeItem: noop },
  fetch: async (u, init) => {
    const body = init && init.body ? JSON.parse(init.body) : null;
    const data = init && init.method === 'POST' ? await HX.api.post(u, body) : await HX.api.get(u);
    return { ok: true, status: 200, json: async () => data, text: async () => JSON.stringify(data) };
  },
  performance: { now: () => 1000 },
  requestAnimationFrame: (fn) => { fn(); return 0; },
  setTimeout: () => 0, clearTimeout: noop, setInterval: () => 0, clearInterval: noop,
  Promise, Map, Set, Array, Object, Number, String, Math, JSON, Date, RegExp, Error, console,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(asPath, 'utf8'), sandbox, { filename: 'assistant.js' });
vm.runInContext(fs.readFileSync(gsPath, 'utf8'), sandbox, { filename: 'gen_sidebar.js' });

(async () => {
  await HX.genSidebar.init();
  const gsState = HX.genSidebar.getState();
  gsState.allowed = true;
  gsState.prefs.delivery_mode = 'transform_existing_fx';
  const inserted = await HX.genSidebar.applyToStudio();

  const fireKey = (target, active) => {
    document.activeElement = active || document.body;
    const ev = { code: 'KeyG', key: 'g', altKey: true, metaKey: true, ctrlKey: false, target: target || document.body, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
    for (const fn of (docListeners.keydown || [])) fn(ev);
    return { prevented: ev.defaultPrevented, open: gsState.open };
  };

  gsState.open = false;
  const inp = makeEl('input');
  const ta = makeEl('textarea');
  const sel = makeEl('select');
  const ce = makeEl('div'); ce.isContentEditable = true;
  const rInput = fireKey(inp, inp);
  const rTextarea = fireKey(ta, ta);
  const rSelect = fireKey(sel, sel);
  const rEditable = fireKey(ce, ce);
  const rBody = fireKey(document.body, document.body);

  console.log(JSON.stringify({
    refreshExported: typeof HX.refreshFromEngine === 'function',
    inserted,
    error: gsState.error,
    loadFromEngineCalls,
    postedUrls: fetched.map((x) => x.url),
    rInput, rTextarea, rSelect, rEditable, rBody,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = _run_node(self, script, [str(JS / "gen_sidebar.js"), str(JS / "assistant.js")])
        self.assertTrue(res["refreshExported"])
        self.assertEqual(res["error"], "")
        self.assertEqual(res["inserted"], 1)
        self.assertGreaterEqual(res["loadFromEngineCalls"], 1)
        self.assertIn("/api/daw/remix/transform_existing_fx", res["postedUrls"])
        self.assertFalse(res["rInput"]["prevented"])
        self.assertFalse(res["rInput"]["open"])
        self.assertFalse(res["rTextarea"]["prevented"])
        self.assertFalse(res["rSelect"]["prevented"])
        self.assertFalse(res["rEditable"]["prevented"])
        self.assertTrue(res["rBody"]["prevented"])
        self.assertTrue(res["rBody"]["open"])


class CrossModuleHxSeamsTest(unittest.TestCase):
    def test_app_devices_settings_cue_io_automation_seams(self) -> None:
        app_src = (JS / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("HX.lowLatency.enabled()", app_src)
        self.assertIn("HX.lowLatency.getSummary", app_src)
        self.assertNotIn("HX.arrange.follow !== false", app_src)
        self.assertIn("HX.arrange.isFollowing", app_src)
        self.assertNotIn("HX.T.recording", app_src)

        dev_src = (JS / "devices.js").read_text(encoding="utf-8")
        self.assertNotIn("HX.lowLatency.deviceLatencyMs", dev_src)
        self.assertIn("HX.lowLatency.getDeviceLatencyMs", dev_src)

        auto_src = (JS / "automation.js").read_text(encoding="utf-8")
        self.assertNotIn("HX.T.recording", auto_src)
        self.assertIn("HX.T.rec", auto_src)

        script = r"""
const fs = require('fs');
const vm = require('vm');
const [llPath, setPath, cuePath, ioPath, autoPath] = process.argv.slice(1);

const noop = () => {};
function makeEl(tag) {
  const cls = new Set();
  return {
    nodeType: 1, tagName: String(tag || 'div').toUpperCase(), id: '', hidden: false,
    value: '', textContent: '', children: [], attrs: {}, dataset: {},
    style: { setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; } },
    classList: {
      add: (...a) => a.forEach((c) => cls.add(c)),
      remove: (...a) => a.forEach((c) => cls.delete(c)),
      toggle: (c, f) => (f === undefined ? (cls.has(c) ? (cls.delete(c), false) : (cls.add(c), true)) : (f ? (cls.add(c), true) : (cls.delete(c), false))),
      contains: (c) => cls.has(c),
    },
    append(...xs) { this.children.push(...xs); },
    replaceChildren(...xs) { this.children = xs; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] ?? null; },
    addEventListener: noop, removeEventListener: noop,
    querySelector: () => null, querySelectorAll: () => [],
    closest: () => null, remove: noop,
  };
}
const document = {
  body: makeEl('body'), head: makeEl('head'), documentElement: makeEl('html'),
  readyState: 'complete',
  createElement: makeEl,
  querySelector: () => null, querySelectorAll: () => [], getElementById: () => null,
  addEventListener: noop, removeEventListener: noop,
};
const tracks = [
  { id: 't1', name: 'Vox', kind: 'audio', clips: [], devices: [], sends: [], real: false },
  { id: 'b1', name: 'Drum Bus', kind: 'bus', isGroup: true, clips: [], devices: [], sends: [], real: false },
];
const listeners = {};
const HX = {
  S: { ui: { view: 'arrange', trackId: 't1' }, session: { name: 'S', tempo: 120, sampleRate: 48000, tracks, returns: [], master: { id: 'm', name: 'Master', isMaster: true, devices: [], sends: [] } } },
  T: { playing: false, rec: true, metro: false },
  h: (spec, attrs, ...kids) => makeEl(spec),
  $: () => null, $$: () => [],
  on(ev, fn) { (listeners[ev] = listeners[ev] || []).push(fn); },
  emit(ev, d) { (listeners[ev] || []).forEach((fn) => fn(d)); },
  log: noop, toast: noop, info: noop,
  clamp: (v, a, b) => (v < a ? a : v > b ? b : v),
  pos: () => 4.0,
  beatsToSec: (b) => b * 0.5,
  allTracks: () => tracks,
  track: (id) => tracks.find((t) => t.id === id) || null,
  groups: { list: [{ groupId: 'g1', busId: 'b1', name: 'Drums', folded: false, members: [{ trackId: 't1' }] }], hidden: () => false },
  arrange: { dirty: false },
  mcp: { connected: false, tools: [], has: () => false, call: async () => ({}) },
  api: { inApp: false, get: async () => ({}), post: async () => ({}) },
  prefs: { get: (_k, d) => d, set: noop },
};
const sandbox = {
  window: null, globalThis: null, HX, document,
  localStorage: { getItem: () => null, setItem: noop, removeItem: noop },
  performance: { now: () => 1000 },
  setTimeout: () => 0, clearTimeout: noop, setInterval: () => 0, clearInterval: noop,
  Promise, Map, Set, Array, Object, Number, String, Math, JSON, Date, RegExp, Error, console,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(llPath, 'utf8'), sandbox, { filename: 'low_latency.js' });
vm.runInContext(fs.readFileSync(cuePath, 'utf8'), sandbox, { filename: 'cue_monitor.js' });
vm.runInContext(fs.readFileSync(setPath, 'utf8'), sandbox, { filename: 'settings.js' });
vm.runInContext(fs.readFileSync(ioPath, 'utf8'), sandbox, { filename: 'io_routing.js' });
vm.runInContext(fs.readFileSync(autoPath, 'utf8'), sandbox, { filename: 'automation.js' });

(async () => {
  // 1. low_latency <-> settings seams
  HX.lowLatency.state.autoOnArmed = true;
  await HX.lowLatency.configure({ autoOnArmed: false });
  const llAutoAfterFalse = HX.lowLatency.state.autoOnArmed;
  HX.lowLatency.state.engineLatency.pdcSamples = 480;
  HX.lowLatency.state.engineLatency.sampleRate = 48000;
  HX.lowLatency.state.bypassed.set('t1:0', { name: 'LinearPhaseEQ', latencyMs: 12.5 });
  const lat = HX.settings.computeLatency({ sample_rate: 48000, buffer_size: 256, driver_error_comp_ms: 0 });
  const llStats = HX.settings.readLowLatencyStats ? HX.settings.readLowLatencyStats() : null;

  // 2. cueMon init / configure / setDefaultInputMonitoring seams
  const cueExports = {
    init: typeof HX.cueMon.init === 'function',
    configure: typeof HX.cueMon.configure === 'function',
    setDefaultInputMonitoring: typeof HX.cueMon.setDefaultInputMonitoring === 'function',
  };
  let cueInitOk = false;
  let cueDefaultAfter = null;
  let cueAfterConfigure = null;
  if (cueExports.init) { HX.cueMon.init(); cueInitOk = true; }
  if (cueExports.setDefaultInputMonitoring) cueDefaultAfter = HX.cueMon.setDefaultInputMonitoring('in');
  if (cueExports.configure) {
    cueAfterConfigure = await HX.cueMon.configure({ soloMode: 'cue', dimDb: -18, inputMonitoringDefault: 'off' });
  }

  // 3. io_routing HX.groups.list seam
  const audioToOpts = HX.ioRouting.listAudioToOptions(tracks[0]);

  // 4. automation HX.auto.extraHeight & HX.T.rec live automation recording seam
  const hasExtraHeight = typeof HX.auto.extraHeight === 'function';
  const collapsedH = hasExtraHeight ? HX.auto.extraHeight(tracks[0]) : -1;
  const collapsedAllH = hasExtraHeight ? HX.auto.extraHeight() : -1;
  HX.auto.data.t1 = {
    controls: [{ control: 'gain', name: 'Volume' }, { control: 'pan_azimuth', name: 'Pan' }],
    lanes: { gain: { state: 'touch', points: [] }, pan_azimuth: { state: 'touch', points: [] } },
  };
  tracks[0].autoShown = ['gain', 'pan_azimuth'];
  const expandedH = hasExtraHeight ? HX.auto.extraHeight(tracks[0]) : -1;
  const expandedAllH = hasExtraHeight ? HX.auto.extraHeight() : -1;
  const expectedTwoLanes = HX.auto.laneH() * 2;

  HX.autoArm = true;
  HX.T.playing = false;
  HX.T.rec = true;
  tracks[0].faderDb = -4.5;
  HX.emit('param', { trackId: 't1', param: 'fader' });
  const recPts = (HX.auto._recBuffer['t1|gain'] && HX.auto._recBuffer['t1|gain'].points.length) || 0;

  console.log(JSON.stringify({
    llAutoAfterFalse,
    pdcMs: lat.pdc_ms,
    llStats,
    cueExports, cueInitOk, cueDefaultAfter,
    cueSoloAfterCfg: cueAfterConfigure && cueAfterConfigure.soloMode,
    cueDimAfterCfg: cueAfterConfigure && cueAfterConfigure.dimDb,
    cueMonDefAfterCfg: cueAfterConfigure && cueAfterConfigure.defaultInputMonitoring,
    audioToOpts,
    hasExtraHeight, collapsedH, collapsedAllH, expandedH, expandedAllH, expectedTwoLanes,
    recPts,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = _run_node(
            self,
            script,
            [
                str(JS / "low_latency.js"),
                str(JS / "settings.js"),
                str(JS / "cue_monitor.js"),
                str(JS / "io_routing.js"),
                str(JS / "automation.js"),
            ],
        )
        self.assertFalse(res["llAutoAfterFalse"])
        self.assertAlmostEqual(res["pdcMs"], 10.0, places=2)
        self.assertEqual(res["cueExports"], {"init": True, "configure": True, "setDefaultInputMonitoring": True})
        self.assertTrue(res["cueInitOk"])
        self.assertEqual(res["cueDefaultAfter"], "input")
        self.assertEqual(res["cueSoloAfterCfg"], "cue")
        self.assertEqual(res["cueDimAfterCfg"], -18)
        self.assertEqual(res["cueMonDefAfterCfg"], "disk")
        self.assertTrue(any(o["value"] == "bus:b1" and o["label"] == "Grp: Drum Bus" for o in res["audioToOpts"]))
        self.assertTrue(res["hasExtraHeight"])
        self.assertEqual(res["collapsedH"], 0)
        self.assertEqual(res["collapsedAllH"], 0)
        self.assertEqual(res["expandedH"], res["expectedTwoLanes"])
        self.assertEqual(res["expandedAllH"], res["expectedTwoLanes"])
        self.assertGreaterEqual(res["recPts"], 1)

        # Also check settings.js uses setAutoOnArmed / autoOnArmed / bypassedList
        set_src = (JS / "settings.js").read_text(encoding="utf-8")
        self.assertNotIn("setAutoArmed", set_src)
        self.assertNotIn("autoArmed:", set_src)
        self.assertIn("setAutoOnArmed", set_src)
        self.assertIn("autoOnArmed:", set_src)
        self.assertIn("s.bypassedList", set_src)


class ClickDefaultGainTest(unittest.TestCase):
    def test_fresh_session_defaults_to_minus_12db_and_preserves_saved_value(self) -> None:
        script = r"""
const fs = require('fs');
const vm = require('vm');
const [batchdPath, cuePath] = process.argv.slice(1);
const noop = () => {};
const calls = [];
const HX = {
  S: { ui: {}, session: { name: 'Song', tempo: 120, sampleRate: 48000, tracks: [], returns: [], master: { id: 'm', name: 'Master', isMaster: true, devices: [], sends: [] } } },
  T: {},
  h: () => ({ append: noop, setAttribute: noop, addEventListener: noop, classList: { add: noop, remove: noop, toggle: noop, contains: () => false }, style: {} }),
  $: () => null, on: noop, emit: noop, log: noop, toast: noop,
  track: () => null,
  mcp: {
    connected: true,
    tools: ['transport_set_click', 'transport_set_count_in'],
    has: () => true,
    call: async (name, args) => { calls.push([name, args]); return {}; },
  },
};
const sandbox = {
  window: null, globalThis: null, HX,
  document: { body: { classList: { toggle: noop } }, head: null, createElement: () => ({}), getElementById: () => null, querySelector: () => null, addEventListener: noop },
  localStorage: { getItem: () => null, setItem: noop },
  Promise, Map, Set, Array, Object, Number, String, Math, JSON, Date, RegExp, Error, console,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(batchdPath, 'utf8'), sandbox, { filename: 'batchd.js' });
const freshGain = HX.T.clickGainDb;
HX.batchd.applyTransportState({ clickGainDb: -6 });
const afterSaved = HX.T.clickGainDb;
HX.batchd.applyTransportState({ clickGainDb: 0 });
const afterZero = HX.T.clickGainDb;

// Reset HX.T.clickGainDb to undefined and verify cue_monitor fallback is -12
delete HX.T.clickGainDb;
HX.T.metro = true;
vm.runInContext(fs.readFileSync(cuePath, 'utf8'), sandbox, { filename: 'cue_monitor.js' });
(async () => {
  await HX.cueMon.setMetronomeOutput('cue');
  console.log(JSON.stringify({ freshGain, afterSaved, afterZero, calls }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = _run_node(self, script, [str(JS / "batchd.js"), str(JS / "cue_monitor.js")])
        self.assertEqual(res["freshGain"], -12)
        self.assertEqual(res["afterSaved"], -6)
        self.assertEqual(res["afterZero"], 0)
        self.assertEqual(res["calls"][-1][0], "transport_set_click")
        self.assertEqual(res["calls"][-1][1]["gain_db"], -12)


class CopyPasteSafetyAndValidationTest(unittest.TestCase):
    def test_track_type_mismatch_refuses_without_overwriting_source_track(self) -> None:
        body = COPYPASTE_HARNESS + r"""
(async () => {
  const env = makeEnv({ engine: false });
  const { HX, S, tracks, toasts } = env;

  // Seed Scene 1 (row 0) on audio track t1 so we can detect any silent overwrite!
  S.scenes[0].slots[0] = { name: 'Existing Drum Loop', clipId: 'orig_t1_0', len: 4 };
  S.scenes[1].slots[0] = { name: 'Existing Drum Row2', clipId: 'orig_t1_1', len: 4 };

  // 1. Arrangement audio clip -> Session MIDI track t3 (row 0): MUST refuse, MUST NOT overwrite t1:0!
  S.ui.view = 'arrange';
  HX.setSelectedClips(['r1a']);
  HX.copyClip();
  S.ui.view = 'session';
  const arrToMidiOk = await HX.pasteToSession('t3', 0);
  const arrToMidiToast = toasts[toasts.length - 1] || '';
  const t1Row0AfterArr = S.scenes[0].slots[0] && S.scenes[0].slots[0].name;
  const t3Row0AfterArr = S.scenes[0].slots[2];

  // 2. Session audio slot t1:0 -> Session MIDI track t3 (row 1): MUST refuse, MUST NOT overwrite t1:1!
  await HX.copySessionSlots('t1', 0);
  const sesToMidiOk = await HX.pasteToSession('t3', 1);
  const sesToMidiToast = toasts[toasts.length - 1] || '';
  const t1Row1AfterSes = S.scenes[1].slots[0] && S.scenes[1].slots[0].name;
  const t3Row1AfterSes = S.scenes[1].slots[2];

  // 3. Session audio slot t1:0 -> Arrangement MIDI track t3: MUST refuse, MUST NOT paste onto t1!
  const t1CountBefore = tracks[0].clips.length;
  const t3CountBefore = tracks[2].clips.length;
  S.ui.view = 'arrange';
  S.ui.trackId = 't3';
  const sesToArrMidiOk = HX.pasteClip('t3', 24);
  const sesToArrToast = toasts[toasts.length - 1] || '';
  const t1CountAfter = tracks[0].clips.length;
  const t3CountAfter = tracks[2].clips.length;

  console.log(JSON.stringify({
    arrToMidiOk, arrToMidiToast, t1Row0AfterArr, t3Row0AfterArr,
    sesToMidiOk, sesToMidiToast, t1Row1AfterSes, t3Row1AfterSes,
    sesToArrMidiOk, sesToArrToast, t1CountBefore, t1CountAfter, t3CountBefore, t3CountAfter,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = _run_node(self, body, [str(JS / "regions.js"), str(JS / "clips.js")])
        self.assertFalse(res["arrToMidiOk"])
        self.assertTrue(len(res["arrToMidiToast"]) > 0)
        self.assertEqual(res["t1Row0AfterArr"], "Existing Drum Loop")
        self.assertIsNone(res["t3Row0AfterArr"])

        self.assertFalse(res["sesToMidiOk"])
        self.assertTrue(len(res["sesToMidiToast"]) > 0)
        self.assertEqual(res["t1Row1AfterSes"], "Existing Drum Row2")
        self.assertIsNone(res["t3Row1AfterSes"])

        self.assertFalse(res["sesToArrMidiOk"])
        self.assertTrue(len(res["sesToArrToast"]) > 0)
        self.assertEqual(res["t1CountAfter"], res["t1CountBefore"])
        self.assertEqual(res["t3CountAfter"], res["t3CountBefore"])

    def test_fractional_session_row_nan_paste_beat_and_dead_build_scenes_removed(self) -> None:
        clips_src = (JS / "clips.js").read_text(encoding="utf-8")
        self.assertNotIn("buildScenesFromSession", clips_src)

        body = COPYPASTE_HARNESS + r"""
(async () => {
  const env = makeEnv({ engine: false });
  const { HX, S, tracks } = env;

  // Fractional explicitRow in Session paste: must truncate to integer row 1 without TypeError
  S.ui.view = 'arrange';
  HX.setSelectedClips(['r1a']);
  HX.copyClip();
  S.ui.view = 'session';
  const fracOk = await HX.pasteToSession('t1', 1.7);
  const row1Name = S.scenes[1].slots[0] && S.scenes[1].slots[0].name;

  // NaN atBeat in Arrangement paste (Arrangement clipboard)
  S.ui.view = 'arrange';
  S.ui.insertBeat = 12;
  const nanArrOk = HX.pasteClip('t1', NaN);
  const lastArrClip = tracks[0].clips[tracks[0].clips.length - 1];

  // NaN atBeat in Arrangement paste (Session clipboard)
  S.ui.view = 'session';
  await HX.copySessionSlots('t1', 1);
  S.ui.view = 'arrange';
  S.ui.insertBeat = NaN;
  S.transport.pos = 20;
  const nanSesOk = HX.pasteClip('t1', NaN);
  const lastSesClip = tracks[0].clips[tracks[0].clips.length - 1];

  console.log(JSON.stringify({
    fracOk, row1Name,
    nanArrOk, arrStartFinite: Number.isFinite(lastArrClip.start), arrStart: lastArrClip.start,
    nanSesOk, sesStartFinite: Number.isFinite(lastSesClip.start), sesStart: lastSesClip.start,
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = _run_node(self, body, [str(JS / "regions.js"), str(JS / "clips.js")])
        self.assertTrue(res["fracOk"])
        self.assertEqual(res["row1Name"], "Kick A")
        self.assertTrue(res["nanArrOk"])
        self.assertTrue(res["arrStartFinite"])
        self.assertEqual(res["arrStart"], 12)
        self.assertTrue(res["nanSesOk"])
        self.assertTrue(res["sesStartFinite"])
        self.assertEqual(res["sesStart"], 20)


class ShortcutsAndEmulatorCollisionsTest(unittest.TestCase):
    def test_app_keydown_logic_pt_modular_and_looper_guards(self) -> None:
        app_src = (JS / "app.js").read_text(encoding="utf-8")
        start_idx = app_src.index("  const typing = () =>")
        end_idx = app_src.index("  HX.on('engine'")
        key_block = app_src[start_idx:end_idx]

        script = SHORTCUTS_HARNESS.replace("__JS_DIR__", json.dumps(str(JS))) + r"""
load('util.js');
load('shortcuts.js');
const HX = window.HX;
const log = [];
let uiZoom = 100;
const track1 = { id: 't1', name: 'Track 1', mute: false, solo: false, isMaster: false };
HX.S = { ui: { view: 'arrange', trackId: 't1', clipId: null, bottom: 'devices' }, session: { lengthBeats: 64, tracks: [track1], returns: [], master: null } };
HX.T = { playing: false, rec: false, metro: false };
HX.allTracks = () => [track1];
HX.track = (id) => (id === 't1' ? track1 : null);
HX.pos = () => 0;
HX.noEngineScreen = () => false;
HX.modalOpen = () => false;
HX.toggleDock = () => { log.push('toggleDock'); };
HX.addTrack = (k) => { log.push('addTrack:' + k); };
HX.toggleSessionArrange = () => { log.push('switchView'); };
HX.setUiZoomPct = (v) => { uiZoom = v; log.push('uiZoom:' + v); return v; };
HX.getUiZoomPct = () => uiZoom;
HX.setScale = (s) => { log.push('setScale:' + s); };
HX.setView = (v) => { HX.S.ui.view = v; log.push('setView:' + v); };
HX.zoomFit = () => { log.push('zoomFit'); };
HX.arrange = { toggleFollow: () => { log.push('toggleFollow'); return true; } };
HX.tempo = { tap: () => { log.push('tapTempo'); } };
HX.toggleMetro = () => { log.push('toggleMetro'); };
HX.toggleBrowser = () => { log.push('toggleBrowser'); };
HX.toggleTheme = () => { log.push('toggleTheme'); };
HX.toggleDrawMode = () => { log.push('toggleDraw'); };
HX.edit = (_op, _val, lbl) => { log.push('edit:' + lbl); };
HX.undo = () => { log.push('dawUndo'); };
HX.redo = () => { log.push('dawRedo'); };
HX.modularRack = {
  undo: () => { log.push('modUndo'); },
  redo: () => { log.push('modRedo'); },
};
HX.tabTogglesView = () => true;
HX.cardKey = () => false;

const S = HX.S;
const app = { classList: { toggle() {}, remove() {}, contains() { return false; } } };
const pop = null;
function trapTab() {}
function closePop() {}

// Enhance document.dispatchKey with real stopImmediatePropagation semantics
function fireKey(props) {
  let immStopped = false;
  const ev = Object.assign({
    key: '', code: '', metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, repeat: false,
    target: document.body,
    defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; },
    stopPropagation() {},
    stopImmediatePropagation() { immStopped = true; },
  }, props || {});
  for (const fn of (document._listeners.keydown || []).slice()) {
    if (immStopped) break;
    fn(ev);
  }
  return ev;
}

vm.runInContext(""" + json.dumps(
            "const S = window.HX.S; const HX = window.HX; const app = { classList: { toggle() {}, remove() {}, contains() { return false; } } }; const pop = null; function trapTab() {} function closePop() {}\n"
            + key_block
        ) + r""", ctx, { filename: 'app_keys.js' });

// Simulate modular_rack.js listener registered AFTER app.js on document
document.addEventListener('keydown', (e) => {
  if (HX.S.ui.view !== 'modular') return;
  const mod = !!(e.metaKey || e.ctrlKey);
  const k = String(e.key || '').toLowerCase();
  if (mod && !e.altKey && k === 'z') {
    e.preventDefault();
    if (e.shiftKey) HX.modularRack.redo();
    else HX.modularRack.undo();
  }
});

// 1. Logic keymap: Opt+Cmd+A -> addAudioTrack (NOT toggleDock)
HX.setKeymap('logic');
log.length = 0;
fireKey({ metaKey: true, altKey: true, code: 'KeyA', key: 'å' });
const logicOptCmdA = log.slice();

// 2. Default keymap: Opt+Cmd+A -> toggleDock
HX.setKeymap('ableton');
log.length = 0;
fireKey({ metaKey: true, altKey: true, code: 'KeyA', key: 'å' });
const defaultOptCmdA = log.slice();

// 3. PT keymap: Cmd+= -> switchView (NOT uiZoom)
HX.setKeymap('pt');
log.length = 0;
fireKey({ metaKey: true, key: '=', code: 'Equal' });
const ptCmdEq = log.slice();

// 4. Default keymap: Cmd+= -> uiZoom
HX.setKeymap('ableton');
log.length = 0;
fireKey({ metaKey: true, key: '=', code: 'Equal' });
const defaultCmdEq = log.slice();

// 5. Modular view: Cmd+Z / Shift+Cmd+Z run ONCE (not twice!)
HX.S.ui.view = 'modular';
log.length = 0;
fireKey({ metaKey: true, key: 'z', code: 'KeyZ' });
fireKey({ metaKey: true, shiftKey: true, key: 'z', code: 'KeyZ' });
const modUndoRedo = log.slice();

// 6. Modular view: single letters Z, S, F, T, K, X, Y do NOT fire global shortcuts or switch to Arrange
HX.setKeymap('logic');
log.length = 0;
for (const ch of ['z', 'Z', 's', 'f', 't', 'k', 'x', 'y']) {
  fireKey({ key: ch, code: 'Key' + ch.toUpperCase() });
}
const modSingleLetters = log.slice();
const viewAfterModLetters = HX.S.ui.view;

// 7. Looper view in PT keymap: bare digit '7' does NOT toggle metronome
HX.setKeymap('pt');
HX.S.ui.view = 'looper';
log.length = 0;
fireKey({ key: '7', code: 'Digit7' });
const looperDigit7 = log.slice();

// Sanity: PT keymap digit '7' in Arrange still toggles metronome
HX.S.ui.view = 'arrange';
log.length = 0;
fireKey({ key: '7', code: 'Digit7' });
const arrangeDigit7 = log.slice();

console.log(JSON.stringify({
  logicOptCmdA, defaultOptCmdA, ptCmdEq, defaultCmdEq,
  modUndoRedo, modSingleLetters, viewAfterModLetters,
  looperDigit7, arrangeDigit7,
}));
"""
        res = _run_node(self, script)
        self.assertEqual(res["logicOptCmdA"], ["addTrack:audio"])
        self.assertEqual(res["defaultOptCmdA"], ["toggleDock"])
        self.assertEqual(res["ptCmdEq"], ["switchView"])
        self.assertEqual(res["defaultCmdEq"], ["uiZoom:110"])
        self.assertEqual(res["modUndoRedo"], ["modUndo", "modRedo"])
        self.assertEqual(res["modSingleLetters"], [])
        self.assertEqual(res["viewAfterModLetters"], "modular")
        self.assertEqual(res["looperDigit7"], [])
        self.assertEqual(res["arrangeDigit7"], ["toggleMetro"])

    def test_emulator_behaviors_exempt_views_escape_and_pt_session_copy_paste(self) -> None:
        script = (
            SHORTCUTS_HARNESS.replace("__JS_DIR__", json.dumps(str(JS)))
            + _EMU_HARNESS_EXTRA
            + r"""
load('util.js');
load('shortcuts.js');
load('emulator.js');
load('emulator_behaviors.js');

const HX = window.HX;
const log = [];
HX.S = { ui: { view: 'arrange', zoom: 1, snap: true, trackId: 't1', clipId: null }, session: { tracks: [] } };
HX.arrange = {
  stepGrid: (d) => log.push('grid:' + d),
  toggleTriplet: () => log.push('triplet'),
  toggleSnap: () => log.push('snap'),
};
HX.copyClip = () => log.push('arrCopy');
HX.cutClip = () => log.push('arrCut');
HX.pasteClip = () => log.push('arrPaste');
HX.copySessionSlots = () => log.push('sesCopy');
HX.cutSessionSlots = () => log.push('sesCut');
HX.pasteToSession = () => log.push('sesPaste');
let tourOpen = false;
HX.tour = { isOpen: () => tourOpen };

// 1. Live-style emulator: exempt modular, looper, dj, controller from single-key & Cmd+1..4 hijacks
HX.emulator.set('ableton', { silent: true });
const exemptChecks = {};
for (const v of ['modular', 'looper', 'dj', 'controller', 'review']) {
  HX.S.ui.view = v;
  const eSingle = document.dispatchKey({ key: 'a', code: 'KeyA' });
  const eCmd1 = document.dispatchKey({ key: '1', code: 'Digit1', metaKey: true });
  const eCmd4 = document.dispatchKey({ key: '4', code: 'Digit4', metaKey: true });
  exemptChecks[v] = [eSingle.defaultPrevented, eCmd1.defaultPrevented, eCmd4.defaultPrevented];
}
HX.S.ui.view = 'arrange';
const arrCmd1 = document.dispatchKey({ key: '1', code: 'Digit1', metaKey: true }).defaultPrevented;

// 2. PT emulator: Escape NOT swallowed when popover/tour open OR in modular/looper/dj/controller
HX.emulator.set('pt', { silent: true });
HX.S.ui.view = 'arrange';
const popEl = document.querySelector('#emulatorPop');
popEl.hidden = false;
const escWithPop = document.dispatchKey({ key: 'Escape' }).defaultPrevented;
popEl.hidden = true;

tourOpen = true;
const escWithTour = document.dispatchKey({ key: 'Escape' }).defaultPrevented;
tourOpen = false;

const escExemptViews = {};
for (const v of ['modular', 'looper', 'dj', 'controller']) {
  HX.S.ui.view = v;
  escExemptViews[v] = document.dispatchKey({ key: 'Escape' }).defaultPrevented;
}
HX.S.ui.view = 'arrange';
const escArrangeClean = document.dispatchKey({ key: 'Escape' }).defaultPrevented;

// 3. PT emulator in Session view: c/x/v route to Session copy/cut/paste, NOT Arrangement
HX.S.ui.view = 'session';
log.length = 0;
document.dispatchKey({ key: 'c', code: 'KeyC' });
document.dispatchKey({ key: 'x', code: 'KeyX' });
document.dispatchKey({ key: 'v', code: 'KeyV' });
const ptSessionCxv = log.slice();

console.log(JSON.stringify({
  exemptChecks, arrCmd1,
  escWithPop, escWithTour, escExemptViews, escArrangeClean,
  ptSessionCxv,
}));
"""
        )
        res = _run_node(self, script)
        for v in ("modular", "looper", "dj", "controller", "review"):
            self.assertEqual(res["exemptChecks"][v], [False, False, False], v)
        self.assertTrue(res["arrCmd1"])
        self.assertFalse(res["escWithPop"])
        self.assertFalse(res["escWithTour"])
        for v in ("modular", "looper", "dj", "controller"):
            self.assertFalse(res["escExemptViews"][v], v)
        self.assertTrue(res["escArrangeClean"])
        self.assertEqual(res["ptSessionCxv"], ["sesCopy", "sesCut", "sesPaste"])

    def test_arrange_shortcuts_guarded_in_session_and_menu_labels_and_help_table(self) -> None:
        html = (DAW / "index.html").read_text(encoding="utf-8")
        view_pop = html[html.index('id="viewPop"'):html.index('id="emulatorMenuWrap"')]
        self.assertEqual(view_pop.count("<kbd>⌥⇧P</kbd>"), 1, "View menu must not duplicate ⌥⇧P")
        self.assertIn('id="btnViewTogglePush3"', view_pop)

        script = SHORTCUTS_HARNESS.replace("__JS_DIR__", json.dumps(str(JS))) + r"""
load('util.js');
load('mock.js');
load('mcp.js');
load('store.js');
load('transport.js');
load('trackview.js');
load('shortcuts.js');
load('arrange.js');

const HX = window.HX;
HX.loadMock();
const log = [];
HX.insertEmptyMidiClip = () => log.push('insertMidi');
HX.quantizeSelectedClip = () => log.push('quantize');
HX.duplicateClip = () => log.push('duplicate');
HX.noEngineScreen = () => false;
HX.modalOpen = () => false;

function fire(props) {
  const ev = Object.assign({
    key: '', code: '', metaKey: false, ctrlKey: false, altKey: false, shiftKey: false,
    target: document.body,
    defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; },
    stopImmediatePropagation() {},
  }, props);
  for (const fn of (document._listeners.keydown || []).slice()) fn(ev);
  return ev;
}

HX.S.ui.view = 'session';
log.length = 0;
fire({ metaKey: true, key: 'd' });
fire({ metaKey: true, shiftKey: true, key: 'm' });
fire({ metaKey: true, key: 'u' });
const inSession = log.slice();

HX.S.ui.view = 'arrange';
log.length = 0;
fire({ metaKey: true, key: 'd' });
fire({ metaKey: true, shiftKey: true, key: 'm' });
fire({ metaKey: true, key: 'u' });
const inArrange = log.slice();

const allBinds = new Set();
for (const entry of HX.SHORTCUTS) {
  for (const b of (entry.binds || [])) allBinds.add(b);
}
console.log(JSON.stringify({
  inSession, inArrange,
  hasAltShiftP: allBinds.has('Alt+Shift+P'),
  hasShiftEsc: allBinds.has('Shift+Escape'),
}));
"""
        res = _run_node(self, script)
        self.assertEqual(res["inSession"], [])
        self.assertEqual(res["inArrange"], ["duplicate", "insertMidi", "quantize"])
        self.assertTrue(res["hasAltShiftP"])
        self.assertTrue(res["hasShiftEsc"])


if __name__ == "__main__":
    unittest.main()
