"""Unit tests for HypnoMix Modular Rack DSP Engine and 22-Node Verlet Patch Cables.

Runs hypnomix/app/daw/js/modular_audio.js and hypnomix/app/daw/js/modular_cables.js
inside a clean Node.js VM sandbox (both headless and with mock DOM/WebAudio).
"""
import json
import re
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"
AUDIO_JS = DAW_JS / "modular_audio.js"
CABLES_JS = DAW_JS / "modular_cables.js"


def _run_node(body: str):
    """Execute JS assertions inside a fresh Node.js VM with HX namespace + mock storage/DOM."""
    harness = f"""
const fs = require('fs');
const vm = require('vm');

function makeClassList() {{
  const set = new Set();
  return {{
    add(...cs) {{ cs.forEach((c) => c && set.add(c)); }},
    remove(...cs) {{ cs.forEach((c) => set.delete(c)); }},
    toggle(c, force) {{
      const on = force !== undefined ? !!force : !set.has(c);
      if (on) set.add(c); else set.delete(c);
      return on;
    }},
    contains(c) {{ return set.has(c); }},
  }};
}}

function makeCanvasCtx() {{
  const ops = [];
  const noop = () => {{}};
  return new Proxy({{
    ops,
    setTransform: noop,
    clearRect: () => ops.push('clearRect'),
    beginPath: noop,
    closePath: noop,
    moveTo: noop,
    lineTo: noop,
    quadraticCurveTo: noop,
    stroke: () => ops.push('stroke'),
    fill: () => ops.push('fill'),
    arc: noop,
    fillRect: noop,
    save: noop,
    restore: noop,
    translate: noop,
    rotate: noop,
    setLineDash: noop,
  }}, {{
    get(t, k) {{ return k in t ? t[k] : noop; }},
    set(t, k, v) {{ t[k] = v; return true; }},
  }});
}}

function makeEl(tag, rect) {{
  const attrs = Object.create(null);
  const listeners = Object.create(null);
  const styleMap = Object.create(null);
  const el = {{
    nodeType: 1,
    tagName: String(tag || 'DIV').toUpperCase(),
    children: [],
    parentNode: null,
    clientWidth: (rect && rect.width) || 800,
    clientHeight: (rect && rect.height) || 400,
    width: (rect && rect.width) || 800,
    height: (rect && rect.height) || 400,
    classList: makeClassList(),
    style: new Proxy(styleMap, {{
      get(t, k) {{ return t[k] || ''; }},
      set(t, k, v) {{ t[k] = String(v); return true; }},
    }}),
    append(...kids) {{
      kids.flat().forEach((k) => {{
        if (!k) return;
        k.parentNode = el;
        el.children.push(k);
      }});
    }},
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    getAttribute(k) {{ return k in attrs ? attrs[k] : null; }},
    removeAttribute(k) {{ delete attrs[k]; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{
      if (listeners[ev]) listeners[ev] = listeners[ev].filter((f) => f !== fn);
    }},
    dispatchEvent(ev) {{
      const event = Object.assign({{
        target: el,
        preventDefault() {{}},
        stopPropagation() {{}},
      }}, ev);
      (listeners[event.type] || []).slice().forEach((fn) => fn(event));
    }},
    getBoundingClientRect() {{
      return rect || {{ left: 0, top: 0, width: el.clientWidth, height: el.clientHeight }};
    }},
    getContext() {{ return (el._ctx = el._ctx || makeCanvasCtx()); }},
    querySelectorAll(sel) {{
      const parts = sel.split(',').map((s) => s.trim()).filter(Boolean);
      const out = [];
      const walk = (node) => {{
        for (const ch of (node.children || [])) {{
          const matches = parts.some((p) => {{
            const m = p.match(/^\\[([\\w-]+)(?:=['"]?([^'"\\]]+)['"]?)?\\]$/);
            if (!m) return false;
            const val = ch.getAttribute(m[1]);
            return m[2] !== undefined ? val === m[2] : val !== null;
          }});
          if (matches) out.push(ch);
          walk(ch);
        }}
      }};
      walk(el);
      return out;
    }},
  }};
  return el;
}}

const storageMap = new Map();
const localStorageMock = {{
  getItem(k) {{ return storageMap.has(k) ? storageMap.get(k) : null; }},
  setItem(k, v) {{ storageMap.set(k, String(v)); }},
  removeItem(k) {{ storageMap.delete(k); }},
  clear() {{ storageMap.clear(); }},
}};

const bus = Object.create(null);
const winListeners = Object.create(null);
const apiCalls = [];

const sandbox = {{
  console,
  Math,
  JSON,
  Number,
  String,
  Boolean,
  Array,
  Object,
  Map,
  Set,
  Promise,
  Float32Array,
  Uint8Array,
  setTimeout,
  clearTimeout,
  setInterval,
  clearInterval,
  performance: {{ now: () => Date.now() }},
  localStorage: localStorageMock,
  makeEl,
  apiCalls,
  bus,
}};
sandbox.globalThis = sandbox;
sandbox.window = sandbox;
sandbox.addEventListener = (ev, fn) => {{ (winListeners[ev] = winListeners[ev] || []).push(fn); }};
sandbox.removeEventListener = (ev, fn) => {{
  if (winListeners[ev]) winListeners[ev] = winListeners[ev].filter((f) => f !== fn);
}};
sandbox.dispatchWinEvent = (ev) => {{
  (winListeners[ev.type] || []).slice().forEach((fn) => fn(ev));
}};

sandbox.HX = {{
  S: {{ session: {{ tempo: 140 }} }},
  T: {{ playing: false }},
  on(ev, fn) {{ (bus[ev] = bus[ev] || []).push(fn); return () => {{}}; }},
  emit(ev, data) {{ (bus[ev] || []).slice().forEach((f) => f(data)); }},
  api: {{
    inApp: true,
    post(path, payload) {{
      apiCalls.push({{ path, payload }});
      return Promise.resolve({{ ok: true }});
    }},
  }},
}};

const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(AUDIO_JS))}, 'utf8'), ctx, {{ filename: 'modular_audio.js' }});
vm.runInContext(fs.readFileSync({json.dumps(str(CABLES_JS))}, 'utf8'), ctx, {{ filename: 'modular_cables.js' }});

const result = vm.runInContext(`(() => {{
{body}
}})()`, ctx);
process.stdout.write(JSON.stringify(result === undefined ? null : result));
"""
    proc = subprocess.run(
        ["node", "-e", harness],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False, timeout=_timeouts.scaled(120),
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Node VM failed (code {proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout) if proc.stdout.strip() else None


class TestModularEngineAndCables(unittest.TestCase):
    def test_csp_compliance_and_iife_wrapper(self):
        for path in (AUDIO_JS, CABLES_JS):
            src = path.read_text(encoding="utf-8")
            self.assertIn("'use strict'", src)
            self.assertNotIn("innerHTML", src)
            self.assertNotIn("outerHTML", src)
            self.assertNotIn("insertAdjacentHTML", src)
            self.assertIsNone(re.search(r"\beval\s*\(", src), f"eval() forbidden in {path.name}")
            self.assertIsNone(re.search(r"new\s+Function\b", src), f"new Function forbidden in {path.name}")
            self.assertIsNone(
                re.search(r"<[a-z][^>\n]+\bon[a-z]+\s*=|\bsetAttribute\s*\(\s*['\"]on", src, re.IGNORECASE),
                f"inline handler forbidden in {path.name}",
            )

    def test_all_10_modules_exist_with_valid_params_and_jacks(self):
        res = _run_node("""
            const ma = window.HX.modularAudio;
            ma.init();
            const expectedIds = ['seq', 'vco', 'lfo', 'adsr', 'vcf', 'drums', 'delay', 'reverb', 'mixer', 'crt'];
            const actualIds = ma.MODULES.map((m) => m.id);
            const invalid = [];
            for (const mod of ma.MODULES) {
              if (!mod.title || !mod.subtitle || !mod.hp || !mod.finish) invalid.push(mod.id + ':meta');
              if (!Array.isArray(mod.params) || !mod.params.length) invalid.push(mod.id + ':params');
              if (!Array.isArray(mod.jacks) || !mod.jacks.length) invalid.push(mod.id + ':jacks');
              for (const p of mod.params) {
                if (!p.id || !p.label || !p.type || p.default === undefined) invalid.push(mod.id + '.' + p.id);
              }
              for (const j of mod.jacks) {
                if (!j.id || (j.dir !== 'in' && j.dir !== 'out') || !['audio', 'cv', 'gate'].includes(j.type)) {
                  invalid.push(mod.id + '.jack.' + j.id);
                }
              }
            }
            return { expectedIds, actualIds, invalid };
        """)
        self.assertEqual(res["actualIds"], res["expectedIds"])
        self.assertEqual(res["invalid"], [])

    def test_all_5_presets_load_and_export_import_roundtrip(self):
        res = _run_node("""
            const ma = window.HX.modularAudio;
            ma.init();
            const expectedPresets = [
              'hypnotic-acid-lead',
              'berlin-school-pulse',
              'analog-electro-kit',
              'fm-cosmic-drone',
              'deep-dub-chord',
            ];
            const loaded = [];
            const badCables = [];
            const badSteps = [];
            for (const id of expectedPresets) {
              const ok = ma.loadPreset(id);
              loaded.push(ok);
              const st = ma.getState();
              if (!Array.isArray(st.steps) || st.steps.length !== 16) badSteps.push(id + ':len');
              for (const s of st.steps) {
                if (s.note < 36 || s.note > 84) badSteps.push(id + ':note:' + s.note);
              }
              if (!Array.isArray(st.cables) || st.cables.length < 6) badCables.push(id + ':count');
              for (const c of st.cables) {
                if (!ma.canConnect(c.from, c.to)) badCables.push(id + ':' + c.from + '->' + c.to);
              }
            }

            ma.loadPreset('berlin-school-pulse');
            ma.setParam('vcf', 'cutoff', 2345);
            ma.setStep(3, { note: 64, gate: true, accent: true, slide: true });
            const exported = ma.exportJSON();
            ma.loadPreset('deep-dub-chord');
            const impOk = ma.importJSON(exported);
            const after = ma.getState();

            const bad1 = ma.importJSON('{not valid json');
            const bad2 = ma.importJSON('[]');
            const bad3 = ma.importJSON({ unrelated: 1 });
            const bad4 = ma.importJSON(null);

            return {
              presetIds: ma.PRESETS.map((p) => p.id),
              expectedPresets,
              loaded,
              badCables,
              badSteps,
              impOk: impOk.ok,
              cutoffAfter: ma.getParam('vcf', 'cutoff'),
              step3: after.steps[3],
              presetAfter: after.presetId,
              bads: [bad1, bad2, bad3, bad4].map((x) => ({ ok: x.ok, hasErr: !!x.error })),
            };
        """)
        self.assertEqual(res["presetIds"], res["expectedPresets"])
        self.assertEqual(res["loaded"], [True] * 5)
        self.assertEqual(res["badCables"], [])
        self.assertEqual(res["badSteps"], [])
        self.assertTrue(res["impOk"])
        self.assertEqual(res["cutoffAfter"], 2345)
        self.assertEqual(res["step3"], {"note": 64, "gate": True, "accent": True, "slide": True})
        self.assertEqual(res["presetAfter"], "berlin-school-pulse")
        for b in res["bads"]:
            self.assertFalse(b["ok"])
            self.assertTrue(b["hasErr"])

    def test_filter_response_slopes_and_modes(self):
        res = _run_node("""
            const ma = window.HX.modularAudio;
            ma.init();
            ma.setParam('vcf', 'cutoff', 1000);
            ma.setParam('vcf', 'res', 0);

            ma.setParam('vcf', 'mode', 'LP');
            ma.setParam('vcf', 'slope', '12dB');
            const lp12 = ma.getFilterResponse(96);
            ma.setParam('vcf', 'slope', '24dB');
            const lp24 = ma.getFilterResponse(96);

            ma.setParam('vcf', 'mode', 'HP');
            ma.setParam('vcf', 'slope', '24dB');
            const hp24 = ma.getFilterResponse(96);

            ma.setParam('vcf', 'mode', 'BP');
            ma.setParam('vcf', 'slope', '24dB');
            const bp24 = ma.getFilterResponse(96);

            const custom48 = ma.getFilterResponse(48);

            return {
              len96: lp24.length,
              len48: custom48.length,
              lp12Low: lp12[0],
              lp12High: lp12[88],
              lp24Low: lp24[0],
              lp24High: lp24[88],
              hp24Low: hp24[0],
              hp24High: hp24[88],
              bp24Low: bp24[0],
              bp24Mid: bp24[54],
              bp24High: bp24[95],
              allFinite: lp24.every(Number.isFinite) && hp24.every(Number.isFinite) && bp24.every(Number.isFinite),
            };
        """)
        self.assertEqual(res["len96"], 96)
        self.assertEqual(res["len48"], 48)
        self.assertTrue(res["allFinite"])
        # LP passes low frequencies (~0 dB) and attenuates high frequencies; 24dB cuts ~2x deeper in dB than 12dB
        self.assertGreater(res["lp12Low"], -1.0)
        self.assertLess(res["lp12High"], -15.0)
        self.assertLess(res["lp24High"], res["lp12High"] - 15.0)
        # HP attenuates low frequencies and passes high frequencies
        self.assertLess(res["hp24Low"], -40.0)
        self.assertGreater(res["hp24High"], -1.0)
        # BP peaks near cutoff (~1000 Hz around bin 54 of 96 log-spaced 20..20k) and attenuates both extremes
        self.assertGreater(res["bp24Mid"], res["bp24Low"] + 20.0)
        self.assertGreater(res["bp24Mid"], res["bp24High"] + 20.0)

    def test_can_connect_and_cable_normalization(self):
        res = _run_node("""
            const ma = window.HX.modularAudio;
            ma.init();
            ma.clearCables();
            const validFwd = ma.canConnect('vco.main_out', 'vcf.audio_in');
            const validRev = ma.canConnect('vcf.audio_in', 'vco.main_out');
            const invalidInIn = ma.canConnect('vcf.audio_in', 'mixer.in1');
            const invalidOutOut = ma.canConnect('vco.main_out', 'seq.pitch_out');
            const invalidSelfSameJack = ma.canConnect('vco.main_out', 'vco.main_out');
            const invalidSelfSameMod = ma.canConnect('vco.main_out', 'vco.fm_in');
            const invalidUnknown = ma.canConnect('vco.nope', 'vcf.audio_in');

            const addedRev = ma.addCable('vcf.audio_in', 'vco.main_out');
            const addedDup = ma.addCable('vco.main_out', 'vcf.audio_in');
            const cablesAfterAdd = ma.getCables();
            const removedCount = ma.removeCablesAtJack('vcf.audio_in');
            const cablesAfterRemove = ma.getCables();

            return {
              validFwd,
              validRev,
              invalidInIn,
              invalidOutOut,
              invalidSelfSameJack,
              invalidSelfSameMod,
              invalidUnknown,
              addedRev,
              addedDupId: addedDup && addedDup.id,
              countAfterAdd: cablesAfterAdd.length,
              removedCount,
              countAfterRemove: cablesAfterRemove.length,
            };
        """)
        self.assertTrue(res["validFwd"])
        self.assertTrue(res["validRev"])
        self.assertFalse(res["invalidInIn"])
        self.assertFalse(res["invalidOutOut"])
        self.assertFalse(res["invalidSelfSameJack"])
        self.assertFalse(res["invalidSelfSameMod"])
        self.assertFalse(res["invalidUnknown"])
        self.assertEqual(res["addedRev"]["from"], "vco.main_out")
        self.assertEqual(res["addedRev"]["to"], "vcf.audio_in")
        self.assertEqual(res["addedRev"]["type"], "audio")
        self.assertEqual(res["addedDupId"], res["addedRev"]["id"])
        self.assertEqual(res["countAfterAdd"], 1)
        self.assertEqual(res["removedCount"], 1)
        self.assertEqual(res["countAfterRemove"], 0)

    def test_verlet_22_node_physics_and_hit_testing(self):
        res = _run_node("""
            const mc = window.HX.modularCables;
            const c1 = mc.createVerletCable(100, 120, 340, 120, { id: 'c1', type: 'cv', slack: 1.2 });
            const nodeCount = c1.nodes.length;
            const initialMidY = c1.nodes[10].y;
            for (let i = 0; i < 60; i++) {
              mc.stepVerletCable(c1, 1 / 60, 980, 10);
            }
            const midNode = c1.nodes[10];
            const firstNode = c1.nodes[0];
            const lastNode = c1.nodes[21];
            const allFinite = c1.nodes.every((n) => Number.isFinite(n.x) && Number.isFinite(n.y));

            const c2 = mc.createVerletCable(100, 320, 340, 320, { id: 'c2', type: 'gate' });
            for (let i = 0; i < 60; i++) mc.stepVerletCable(c2, 1 / 60, 980, 10);
            const hitNearC1 = mc.nearestCableAt([c1, c2], midNode.x, midNode.y + 3, 14);
            const hitMiss = mc.nearestCableAt([c1, c2], 10, 10, 14);

            return {
              NODES_PER_CABLE: mc.NODES_PER_CABLE,
              SIGNAL_COLORS: mc.SIGNAL_COLORS,
              nodeCount,
              initialMidY,
              midY: midNode.y,
              first: { x: firstNode.x, y: firstNode.y },
              last: { x: lastNode.x, y: lastNode.y },
              allFinite,
              hitId: hitNearC1 && hitNearC1.id,
              hitMiss,
            };
        """)
        self.assertEqual(res["NODES_PER_CABLE"], 22)
        self.assertEqual(res["nodeCount"], 22)
        self.assertEqual(res["SIGNAL_COLORS"], {"audio": "#f59e0b", "cv": "#22d3ee", "gate": "#4ade80"})
        self.assertEqual(res["first"], {"x": 100, "y": 120})
        self.assertEqual(res["last"], {"x": 340, "y": 120})
        self.assertTrue(res["allFinite"])
        self.assertGreater(res["midY"], 125.0)
        self.assertGreater(res["midY"], res["initialMidY"])
        self.assertEqual(res["hitId"], "c1")
        self.assertIsNone(res["hitMiss"])

    def test_50_step_undo_redo_history(self):
        res = _run_node("""
            const mc = window.HX.modularCables;
            const hist = mc.createHistory(50);
            for (let i = 0; i < 65; i++) {
              hist.push({ step: i, cables: ['c_' + i] }, 'edit ' + i);
            }
            const sizeAfter65 = hist.size();
            const indexAfter65 = hist.index();
            const peek64 = hist.peek();
            const undo1 = hist.undo();
            const undo2 = hist.undo();
            const canRedoAfterUndo = hist.canRedo();
            const redo1 = hist.redo();

            // Push after undo must truncate redo branch
            hist.push({ step: 999, cables: ['branch'] }, 'branch edit');
            const canRedoAfterPush = hist.canRedo();
            const peekAfterBranch = hist.peek();

            // Undo back to oldest kept item (index 0 -> step 15)
            let undoCount = 0;
            let oldest = null;
            while (hist.canUndo()) {
              oldest = hist.undo();
              undoCount += 1;
            }
            const extraUndo = hist.undo();
            hist.clear();

            return {
              MAX_HISTORY: mc.MAX_HISTORY,
              sizeAfter65,
              indexAfter65,
              peek64,
              undo1,
              undo2,
              canRedoAfterUndo,
              redo1,
              canRedoAfterPush,
              peekAfterBranch,
              oldest,
              undoCount,
              extraUndo,
              clearedSize: hist.size(),
              clearedIndex: hist.index(),
            };
        """)
        self.assertEqual(res["MAX_HISTORY"], 50)
        self.assertEqual(res["sizeAfter65"], 50)
        self.assertEqual(res["indexAfter65"], 49)
        self.assertEqual(res["peek64"], {"step": 64, "cables": ["c_64"]})
        self.assertEqual(res["undo1"], {"step": 63, "cables": ["c_63"]})
        self.assertEqual(res["undo2"], {"step": 62, "cables": ["c_62"]})
        self.assertTrue(res["canRedoAfterUndo"])
        self.assertEqual(res["redo1"], {"step": 63, "cables": ["c_63"]})
        self.assertFalse(res["canRedoAfterPush"])
        self.assertEqual(res["peekAfterBranch"], {"step": 999, "cables": ["branch"]})
        self.assertEqual(res["oldest"], {"step": 15, "cables": ["c_15"]})
        self.assertEqual(res["undoCount"], 49)
        self.assertIsNone(res["extraUndo"])
        self.assertEqual(res["clearedSize"], 0)
        self.assertEqual(res["clearedIndex"], -1)

    def test_webaudio_mock_graph_and_playback_lifecycle(self):
        res = _run_node("""
            function makeParam(val) {
              return {
                value: val,
                setValueAtTime(v) { this.value = v; },
                setTargetAtTime(v) { this.value = v; },
                linearRampToValueAtTime(v) { this.value = v; },
                exponentialRampToValueAtTime(v) { this.value = v; },
                cancelScheduledValues() {},
              };
            }
            function makeNode(extra) {
              return Object.assign({
                connect() { return this; },
                disconnect() {},
              }, extra);
            }
            class MockAudioContext {
              constructor() {
                this.sampleRate = 48000;
                this.currentTime = 0.1;
                this.state = 'running';
                this.destination = makeNode({});
              }
              resume() { return Promise.resolve(); }
              close() { this.state = 'closed'; return Promise.resolve(); }
              createGain() { return makeNode({ gain: makeParam(1) }); }
              createOscillator() {
                return makeNode({
                  type: 'sine',
                  frequency: makeParam(440),
                  detune: makeParam(0),
                  start() {},
                  stop() {},
                });
              }
              createConstantSource() {
                return makeNode({ offset: makeParam(0), start() {}, stop() {} });
              }
              createBiquadFilter() {
                return makeNode({ type: 'lowpass', frequency: makeParam(1000), Q: makeParam(1) });
              }
              createWaveShaper() {
                return makeNode({ curve: null, oversample: 'none' });
              }
              createDelay() {
                return makeNode({ delayTime: makeParam(0.2) });
              }
              createConvolver() {
                return makeNode({ buffer: null });
              }
              createChannelSplitter() { return makeNode({}); }
              createChannelMerger() { return makeNode({}); }
              createStereoPanner() { return makeNode({ pan: makeParam(0) }); }
              createDynamicsCompressor() {
                return makeNode({
                  threshold: makeParam(-1),
                  knee: makeParam(6),
                  ratio: makeParam(20),
                  attack: makeParam(0.002),
                  release: makeParam(0.08),
                });
              }
              createAnalyser() {
                return makeNode({
                  fftSize: 256,
                  frequencyBinCount: 128,
                  getFloatTimeDomainData(arr) { for (let i = 0; i < arr.length; i++) arr[i] = Math.sin(i * 0.1) * 0.25; },
                  getByteFrequencyData(arr) { for (let i = 0; i < arr.length; i++) arr[i] = (i * 3) % 255; },
                });
              }
              createBuffer(ch, len) {
                const channels = Array.from({ length: ch }, () => new Float32Array(len));
                return { getChannelData(i) { return channels[i]; } };
              }
              createBufferSource() {
                return makeNode({ buffer: null, start() {}, stop() {} });
              }
            }

            window.AudioContext = MockAudioContext;
            const ma = window.HX.modularAudio;
            ma.init();
            const startRes = ma.startAudio();
            const running1 = ma.isRunning();

            ma.setParam('vco', 'unison', 5);
            ma.setParam('vco', 'fmDepth', 0.4);
            ma.setParam('vcf', 'slope', '12dB');
            ma.setParam('vcf', 'mode', 'BP');
            ma.setParam('delay', 'feedback', 0.6);
            ma.setParam('reverb', 'size', 2.4);
            ma.setParam('mixer', 'master', 0.9);
            ma.setParam('crt', 'mute', false);

            ma.noteOn(57, 0.9);
            ma.triggerDrum('kick', 1.0);
            ma.triggerDrum('snare', 0.85);
            ma.triggerDrum('hat', 0.7);
            ma.setPlaying(true);
            const playing1 = ma.isPlaying();
            const telem = ma.getTelemetry();
            ma.noteOff(57);
            ma.stopAudio();
            const running2 = ma.isRunning();
            const playing2 = ma.isPlaying();
            delete window.AudioContext;

            return {
              startOk: startRes.ok,
              running1,
              playing1,
              running2,
              playing2,
              vuL: telem.vuL,
              peakL: telem.peakL,
              scopeLen: telem.scope.length,
              fftLen: telem.fft.length,
            };
        """)
        self.assertTrue(res["startOk"])
        self.assertTrue(res["running1"])
        self.assertTrue(res["playing1"])
        self.assertFalse(res["running2"])
        self.assertFalse(res["playing2"])
        self.assertGreater(res["vuL"], 0)
        self.assertGreater(res["peakL"], 0)
        self.assertEqual(res["scopeLen"], 256)
        self.assertEqual(res["fftLen"], 128)

    def test_midi_drum_telemetry_presets_and_hx_bus(self):
        res = _run_node("""
            const ma = window.HX.modularAudio;
            ma.init();
            const startRes = ma.startAudio(); // headless: gracefully returns { ok: false } without throwing

            // MIDI noteOn/noteOff + last-note priority
            ma.noteOn(60, 100);
            const t1 = ma.getTelemetry();
            ma.noteOn(67, 0.9);
            const t2 = ma.getTelemetry();
            ma.noteOff(67);
            const t3 = ma.getTelemetry();
            ma.noteOff(60);
            const t4 = ma.getTelemetry();

            // HX bus integration
            window.HX.emit('midi-note', { note: 72, velocity: 110, on: true });
            const tBusOn = ma.getTelemetry();
            window.HX.emit('midi-note', { note: 72, velocity: 0, on: false });

            // Sync tempo via HX.S.session.tempo + tempo/transport events
            ma.setParam('seq', 'sync', true);
            window.HX.emit('tempo', { tempo: 140 });
            const tTempo = ma.getTelemetry();

            // Drum triggers
            const kickOk = ma.triggerDrum('kick', 0.95);
            const snareOk = ma.triggerDrum('snare', 0.8);
            const hatOk = ma.triggerDrum('hihat', 0.7);
            const tDrum = ma.getTelemetry();

            // User presets persistence + API sync
            ma.setParam('vcf', 'cutoff', 3210);
            const saved = ma.saveUserPreset('My Test Lead');
            const allCount = ma.getAllPresets().length;
            const deleted = ma.deleteUserPreset(saved.id);
            const afterDelCount = ma.getAllPresets().length;

            ma.stopAudio();

            return {
              startOk: startRes.ok,
              t1Note: t1.lastMidiNote,
              t1Active: t1.midiActive,
              t2Note: t2.lastMidiNote,
              t3Note: t3.lastMidiNote,
              t3Active: t3.midiActive,
              t4Active: t4.midiActive,
              tBusNote: tBusOn.lastMidiNote,
              tBusActive: tBusOn.midiActive,
              syncedBpm: tTempo.bpm,
              drumsOk: [kickOk, snareOk, hatOk],
              drumKickSignal: tDrum.signalLevels['drums.kick_out'],
              savedName: saved.name,
              allCount,
              deleted,
              afterDelCount,
              apiCallCount: apiCalls.length,
              apiActions: apiCalls.map((c) => c.payload.action),
              telemetryKeys: Object.keys(tDrum).sort(),
              scopeLen: tDrum.scope.length,
              fftLen: tDrum.fft.length,
            };
        """)
        self.assertFalse(res["startOk"])
        self.assertEqual(res["t1Note"], 60)
        self.assertTrue(res["t1Active"])
        self.assertEqual(res["t2Note"], 67)
        self.assertEqual(res["t3Note"], 60)
        self.assertTrue(res["t3Active"])
        self.assertFalse(res["t4Active"])
        self.assertEqual(res["tBusNote"], 72)
        self.assertTrue(res["tBusActive"])
        self.assertEqual(res["syncedBpm"], 140)
        self.assertEqual(res["drumsOk"], [True, True, True])
        self.assertGreater(res["drumKickSignal"], 0.5)
        self.assertEqual(res["savedName"], "My Test Lead")
        self.assertEqual(res["allCount"], 6)
        self.assertTrue(res["deleted"])
        self.assertEqual(res["afterDelCount"], 5)
        self.assertEqual(res["apiActions"], ["save", "delete"])
        self.assertEqual(res["scopeLen"], 128)
        self.assertEqual(res["fftLen"], 64)
        self.assertEqual(
            res["telemetryKeys"],
            sorted([
                "running", "playing", "step", "bpm", "lastMidiNote", "midiActive",
                "scope", "fft", "vuL", "vuR", "peakL", "peakR", "envVal", "lfoVal",
                "signalLevels", "adsrStage",
            ]),
        )

    def test_overlay_drag_compat_highlight_and_unplug(self):
        res = _run_node("""
            const ma = window.HX.modularAudio;
            const mc = window.HX.modularCables;
            ma.init();
            ma.clearCables();

            const rack = makeEl('div', { left: 0, top: 0, width: 800, height: 400 });
            const canvas = makeEl('canvas', { left: 0, top: 0, width: 800, height: 400 });

            const jackOut = makeEl('button', { left: 100, top: 100, width: 16, height: 16 });
            jackOut.setAttribute('data-jack', 'vco.main_out');
            jackOut.setAttribute('data-jack-dir', 'out');
            jackOut.setAttribute('data-jack-type', 'audio');

            const jackIn = makeEl('button', { left: 300, top: 100, width: 16, height: 16 });
            jackIn.setAttribute('data-jack', 'vcf.audio_in');
            jackIn.setAttribute('data-jack-dir', 'in');
            jackIn.setAttribute('data-jack-type', 'audio');

            const jackSameModIn = makeEl('button', { left: 120, top: 160, width: 16, height: 16 });
            jackSameModIn.setAttribute('data-jack', 'vco.fm_in');
            jackSameModIn.setAttribute('data-jack-dir', 'in');
            jackSameModIn.setAttribute('data-jack-type', 'audio');

            rack.append(jackOut, jackIn, jackSameModIn);

            const connected = [];
            const disconnected = [];
            const overlay = mc.createOverlay(canvas, rack, {
              getSignalLevel: () => 0.8,
              onConnect: (from, to) => {
                const c = ma.addCable(from, to);
                connected.push(c);
                overlay.syncCables(ma.getCables());
              },
              onDisconnect: (info) => {
                disconnected.push(info);
                if (info.cable) ma.removeCable(info.cable.id);
                if (info.jack) ma.removeCablesAtJack(info.jack);
                overlay.syncCables(ma.getCables());
              },
            });

            // Drag from IN jack to OUT jack -> auto-normalizes to OUT -> IN
            rack.dispatchEvent({ type: 'pointerdown', button: 0, target: jackIn, clientX: 308, clientY: 108 });
            const compatOutDuringDrag = jackOut.getAttribute('data-jack-compat');
            const compatSameMod = jackSameModIn.getAttribute('data-jack-compat');
            dispatchWinEvent({ type: 'pointermove', target: rack, clientX: 200, clientY: 140 });
            overlay.step(1 / 60);
            dispatchWinEvent({ type: 'pointerup', target: jackOut, clientX: 108, clientY: 108 });

            const countAfterConnect = ma.getCables().length;
            const compatAfterDrop = jackOut.getAttribute('data-jack-compat');

            // Step physics & render
            overlay.setOpacity(0.8);
            overlay.setSlack(1.25);
            for (let i = 0; i < 20; i++) overlay.step(1 / 60);

            // Double-click cable midpoint to unplug
            const ovCable = overlay.getCables()[0];
            const mid = ovCable.nodes[10];
            rack.dispatchEvent({ type: 'dblclick', target: rack, clientX: mid.x, clientY: mid.y });
            const countAfterDblClick = ma.getCables().length;

            // Connect again and right-click jack to unplug
            ma.addCable('vco.main_out', 'vcf.audio_in');
            overlay.syncCables(ma.getCables());
            rack.dispatchEvent({ type: 'contextmenu', target: jackOut, clientX: 108, clientY: 108 });
            const countAfterRightClick = ma.getCables().length;

            overlay.destroy();

            return {
              compatOutDuringDrag,
              compatSameMod,
              compatAfterDrop,
              connectedFrom: connected[0] && connected[0].from,
              connectedTo: connected[0] && connected[0].to,
              countAfterConnect,
              countAfterDblClick,
              countAfterRightClick,
              drawStrokes: canvas._ctx.ops.filter((op) => op === 'stroke').length,
            };
        """)
        self.assertEqual(res["compatOutDuringDrag"], "1")
        self.assertIsNone(res["compatSameMod"])
        self.assertIsNone(res["compatAfterDrop"])
        self.assertEqual(res["connectedFrom"], "vco.main_out")
        self.assertEqual(res["connectedTo"], "vcf.audio_in")
        self.assertEqual(res["countAfterConnect"], 1)
        self.assertEqual(res["countAfterDblClick"], 0)
        self.assertEqual(res["countAfterRightClick"], 0)
        self.assertGreater(res["drawStrokes"], 0)


if __name__ == "__main__":
    unittest.main()
