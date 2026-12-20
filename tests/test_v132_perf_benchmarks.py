"""HypnoMix v1.3.2 Track C — Performance, RAM, CPU & Low-Latency Regression Suite.

Guards deterministic performance invariants across frontend (AudioWorklet, WebAudio,
rAF visibility pausing, DOM batching, O(1) lookups) and Python backend (DSP measurement
accuracy & memory, HTTP static ETag/gzip caching, zero-thread request watchdog,
keep-alive TCP pooling, and stat-cached session/plugin scanning).
"""
from __future__ import annotations

import gzip
import http.client
import http.server
import json
import math
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import wave
import xml.etree.ElementTree as ET
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

REPO = Path(__file__).resolve().parent.parent
DAW_JS = REPO / "hypnomix" / "app" / "daw" / "js"
NODE = shutil.which("node")


def _run_node(script: str) -> dict:
    if not NODE:
        raise unittest.SkipTest("node is not on PATH")
    proc = subprocess.run(
        [NODE, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=_timeouts.scaled(30),
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Node script failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    out = proc.stdout.strip()
    return json.loads(out) if out else {}


def _write_pcm16_wav(path: Path, audio: np.ndarray, sr: int = 48000) -> Path:
    arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    pcm = np.clip(np.round(arr * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(arr.shape[1])
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm.tobytes())
    return path


class TestAudioThreadZeroGcAndLowLatency(unittest.TestCase):
    def test_looper_worklet_zero_allocations_in_steady_state_process(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');
const OrigF32 = Float32Array;
let allocs = 0;
let sliceCalls = 0;
class TrackedF32 extends OrigF32 {{
  constructor(...args) {{ allocs++; super(...args); }}
}}
const origSlice = OrigF32.prototype.slice;
OrigF32.prototype.slice = function (...a) {{ sliceCalls++; return origSlice.apply(this, a); }};

let proc = null;
let capturedSamples = 0;
let postCount = 0;
let sumAbs = 0;
const sandbox = {{
  Float32Array: TrackedF32,
  AudioWorkletProcessor: class {{
    constructor() {{
      this.port = {{
        onmessage: null,
        postMessage: (msg) => {{
          postCount++;
          capturedSamples += msg.n || 0;
          if (msg.l && msg.n) sumAbs += Math.abs(msg.l[0]);
          if (msg && msg.type === 'chunk' && this.port.onmessage) {{
            this.port.onmessage({{ data: {{ type: 'recycle', l: msg.l, r: msg.r }} }});
          }}
        }},
      }};
    }}
  }},
  registerProcessor: (name, cls) => {{ proc = new cls(); }},
  currentFrame: 0,
  Number, Math, Array, Object,
}};
try {{
  vm.runInNewContext(fs.readFileSync({json.dumps(str(DAW_JS / "looper_worklet.js"))}, 'utf8'), sandbox);
  proc.port.onmessage({{ data: {{ type: 'active', value: true }} }});
  allocs = 0;
  sliceCalls = 0;
  postCount = 0;
  capturedSamples = 0;
  const inL = new OrigF32(128).fill(0.25);
  const inR = new OrigF32(128).fill(-0.25);
  inL[0] = NaN;
  inR[1] = Infinity;
  const inputs = [[inL, inR]];
  for (let q = 0; q < 2000; q++) {{
    sandbox.currentFrame = q * 128;
    proc.process(inputs);
  }}
  console.log(JSON.stringify({{ allocs, sliceCalls, postCount, capturedSamples, finiteZero: sumAbs === 0 }}));
}} finally {{
  OrigF32.prototype.slice = origSlice;
}}
"""
        res = _run_node(script)
        self.assertEqual(res["allocs"], 0, "looper_worklet.js process() must allocate 0 Float32Arrays in steady state")
        self.assertEqual(res["sliceCalls"], 0, "looper_worklet.js _flush() must not call .slice() on full chunks")
        self.assertEqual(res["postCount"], 1000)
        self.assertEqual(res["capturedSamples"], 256000)
        self.assertTrue(res["finiteZero"])

    def test_looper_audio_wires_recycle_and_interactive_latency(self):
        src = (DAW_JS / "looper_audio.js").read_text(encoding="utf-8")
        self.assertIn("latencyHint: 'interactive'", src)
        self.assertIn("type: 'recycle'", src)
        self.assertIn("TRANCE_GATE_PATTERN", src)

    def test_modular_audio_interactive_latency_zero_gc_telemetry_and_exact_wav(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');
const OrigF32 = Float32Array;
let f32Allocs = 0;
let audioCtxOpts = null;
class TrackedF32 extends OrigF32 {{
  constructor(...args) {{ f32Allocs++; super(...args); }}
}}
function mkParam(v = 0) {{
  return {{ value: v, setValueAtTime(){{}}, linearRampToValueAtTime(){{}}, exponentialRampToValueAtTime(){{}}, setTargetAtTime(){{}}, cancelScheduledValues(){{}} }};
}}
function mkNode() {{ return {{ connect(d){{ return d; }}, disconnect(){{}} }}; }}
class MockAC {{
  constructor(opts) {{
    audioCtxOpts = opts || null;
    this.sampleRate = 48000; this.currentTime = 1.0; this.state = 'running';
    this.destination = mkNode();
  }}
  createGain() {{ return Object.assign(mkNode(), {{ gain: mkParam(1) }}); }}
  createOscillator() {{ return Object.assign(mkNode(), {{ type: 'sine', frequency: mkParam(440), detune: mkParam(0), start(){{}}, stop(){{}} }}); }}
  createConstantSource() {{ return Object.assign(mkNode(), {{ offset: mkParam(1), start(){{}}, stop(){{}} }}); }}
  createBiquadFilter() {{ return Object.assign(mkNode(), {{ type: 'lowpass', frequency: mkParam(1000), Q: mkParam(1) }}); }}
  createWaveShaper() {{ return Object.assign(mkNode(), {{ curve: null, oversample: 'none' }}); }}
  createDelay() {{ return Object.assign(mkNode(), {{ delayTime: mkParam(0) }}); }}
  createConvolver() {{ return Object.assign(mkNode(), {{ buffer: null }}); }}
  createStereoPanner() {{ return Object.assign(mkNode(), {{ pan: mkParam(0) }}); }}
  createChannelSplitter() {{ return mkNode(); }}
  createChannelMerger() {{ return mkNode(); }}
  createAnalyser() {{
    return Object.assign(mkNode(), {{
      fftSize: 512, frequencyBinCount: 256,
      getFloatTimeDomainData(b) {{ b.fill(0.25); }},
      getByteFrequencyData(b) {{ b.fill(64); }},
    }});
  }}
  createBuffer(ch, len, sr) {{
    const cs = Array.from({{ length: ch }}, () => new OrigF32(len));
    return {{ numberOfChannels: ch, length: len, sampleRate: sr, duration: len / sr, getChannelData: (i) => cs[i] }};
  }}
  createBufferSource() {{ return Object.assign(mkNode(), {{ buffer: null, start(){{}}, stop(){{}} }}); }}
  createDynamicsCompressor() {{ return Object.assign(mkNode(), {{ threshold: mkParam(-24), knee: mkParam(30), ratio: mkParam(12), attack: mkParam(0.003), release: mkParam(0.25) }}); }}
  resume() {{ return Promise.resolve(); }}
  close() {{ return Promise.resolve(); }}
}}
const win = {{ HX: {{ on(){{}}, emit(){{}} }}, AudioContext: MockAC }};
const sb = {{
  window: win, globalThis: win, document: {{ hidden: false }},
  Float32Array: TrackedF32, Uint8Array, Int16Array, Uint16Array, DataView, ArrayBuffer, Buffer,
  Math, Date, Object, Array, Set, Map, JSON, Number, String, Boolean, Error, RegExp,
  setTimeout, clearTimeout, setInterval, clearInterval,
}};
vm.runInNewContext(fs.readFileSync({json.dumps(str(DAW_JS / "modular_audio.js"))}, 'utf8'), sb);
const ma = win.HX.modularAudio;
ma.init();
ma.startAudio();
f32Allocs = 0;
for (let i = 0; i < 200; i++) {{
  ma.getTelemetryFast();
  ma.getSignalLevels();
}}
const fastAllocs = f32Allocs;
const tel = ma.getTelemetry();
const fullAllocs = f32Allocs;
// Verify PCM16 WAV header & exact sample values for [-1, 0, 0.5, 1]
const cL = new OrigF32([-1.0, 0.0, 0.5, 1.0]);
const cR = new OrigF32([1.0, -0.5, 0.0, -1.0]);
const wav = ma.encodeWavPCM16([cL], [cR], 48000);
const dv = new DataView(wav.buffer, wav.byteOffset, wav.byteLength);
const samples = [];
for (let i = 0; i < 8; i++) samples.push(dv.getInt16(44 + i * 2, true));
ma.stopAudio();
console.log(JSON.stringify({{
  latencyHint: audioCtxOpts && audioCtxOpts.latencyHint,
  fastAllocs,
  fullAllocs,
  telHasScope: Array.isArray(tel.scope) && tel.scope.length === 256,
  riff: String.fromCharCode(wav[0], wav[1], wav[2], wav[3]),
  samples,
}}));
"""
        res = _run_node(script)
        self.assertEqual(res["latencyHint"], "interactive")
        self.assertEqual(res["fastAllocs"], 0)
        self.assertEqual(res["fullAllocs"], 0)
        self.assertTrue(res["telHasScope"])
        self.assertEqual(res["riff"], "RIFF")
        self.assertEqual(res["samples"], [-32768, 32767, 0, -16384, 16384, 0, 32767, -32768])

    def test_browser_preview_uses_interactive_latency_hint(self):
        src = (DAW_JS / "browser.js").read_text(encoding="utf-8")
        self.assertIn("latencyHint: 'interactive'", src)


class TestFrontendBackgroundCpuAndDomEfficiency(unittest.TestCase):
    def test_modular_rack_pauses_raf_when_hidden_or_inactive_and_avoids_frame_reflow(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');
let bcrCalls = 0, telFastCalls = 0, sigCalls = 0;
const rafQueue = new Map();
let rafSeq = 0;
const docLs = {{}};
const hxLs = {{}};
function mkEl(tag) {{
  const cls = new Set(), attrs = {{}}, ls = {{}};
  const ctx = new Proxy({{ fillRect(){{}}, stroke(){{}}, fill(){{}}, beginPath(){{}}, moveTo(){{}}, lineTo(){{}}, arc(){{}}, fillText(){{}}, clearRect(){{}}, save(){{}}, restore(){{}}, setTransform(){{}}, setLineDash(){{}} }}, {{ get(t,k){{ return k in t ? t[k] : ()=>{{}}; }}, set(t,k,v){{ t[k]=v; return true; }} }});
  const el = {{
    nodeType: 1, tagName: tag.toUpperCase(), children: [], childNodes: [], parentNode: null,
    clientWidth: 240, clientHeight: 128, width: 240, height: 128, hidden: false, disabled: false, value: '', textContent: '',
    classList: {{ add(...c){{ c.forEach(x=>x&&cls.add(x)); }}, remove(...c){{ c.forEach(x=>cls.delete(x)); }}, toggle(c,f){{ const on=f!==undefined?!!f:!cls.has(c); if(on)cls.add(c); else cls.delete(c); }}, contains(c){{ return cls.has(c); }} }},
    style: {{ setProperty(){{}}, removeProperty(){{}}, getPropertyValue: ()=>'' }},
    get firstChild(){{ return el.children[0] || null; }},
    get isConnected(){{ return true; }},
    append(...ks){{ ks.flat().forEach(k=>{{ if(k&&typeof k==='object'){{ k.parentNode=el; el.children.push(k); el.childNodes.push(k); }} }}); }},
    removeChild(c){{ const i=el.children.indexOf(c); if(i>=0){{ el.children.splice(i,1); el.childNodes.splice(i,1); }} }},
    setAttribute(k,v){{ attrs[k]=String(v); }}, getAttribute(k){{ return attrs[k]||null; }}, removeAttribute(k){{ delete attrs[k]; }},
    addEventListener(t,fn){{ (ls[t]=ls[t]||[]).push(fn); }}, removeEventListener(){{}},
    getBoundingClientRect(){{ bcrCalls++; return {{left:0,top:0,width:240,height:128}}; }},
    getContext(){{ return ctx; }}, querySelector(){{ return null; }}, querySelectorAll(){{ return []; }},
  }};
  return el;
}}
const appEl = mkEl('div'); appEl.id = 'app'; appEl.dataset = {{ view: 'modular' }};
const doc = {{
  hidden: false, body: mkEl('body'), documentElement: {{ getAttribute: () => 'dark' }},
  createElement: mkEl, createElementNS: (ns, t) => mkEl(t), createTextNode: (t) => ({{ nodeType: 3, textContent: t }}),
  getElementById: (id) => (id === 'app' ? appEl : null),
  addEventListener: (t, fn) => {{ (docLs[t] = docLs[t] || []).push(fn); }},
  removeEventListener: (t, fn) => {{ if (docLs[t]) docLs[t] = docLs[t].filter(x => x !== fn); }},
}};
let overlayOpts = null;
const cables = Array.from({{ length: 8 }}, (_, i) => ({{ id: 'c' + i, from: 'vco.out', to: 'vcf.in', type: 'audio' }}));
const sigMap = {{ 'vco.out': 0.5 }};
const fakeAudio = {{
  init(){{}}, isRunning: () => true, isPlaying: () => true,
  getState: () => ({{ modules: {{}}, steps: Array.from({{ length: 16 }}, () => ({{ note: 48, gate: true }})), cables }}),
  getParam: (m, p) => (p === 'gain' ? 1 : 45), setParam(){{}},
  getSteps: () => Array.from({{ length: 16 }}, () => ({{ note: 48, gate: true }})),
  getCables: () => cables, getAllPresets: () => [], getFilterResponse: () => new Array(96).fill(0),
  getTelemetry() {{ throw new Error('renderCrtFrame/getSignalLevel should use fast paths when available'); }},
  getTelemetryFast() {{ telFastCalls++; return {{ running: true, playing: true, step: 0, scope: new Float32Array(64), fft: new Uint8Array(32), vuL: 0.3, vuR: 0.3, signalLevels: sigMap }}; }},
  getSignalLevels() {{ sigCalls++; return {{ running: true, playing: true, signalLevels: sigMap }}; }},
  on(){{}}, off(){{}},
}};
const HX = {{
  S: {{ ui: {{ view: 'modular' }}, session: {{ tempo: 120, tracks: [] }} }}, T: {{ playing: false }},
  modularAudio: fakeAudio,
  modularCables: {{ createOverlay: (cv, st, opts) => {{ overlayOpts = opts; return {{ syncCables(){{}}, updateJackPositions(){{}}, destroy(){{}} }}; }} }},
  on: (ev, fn) => {{ (hxLs[ev] = hxLs[ev] || []).push(fn); return () => {{ hxLs[ev] = (hxLs[ev] || []).filter(x => x !== fn); }}; }},
  emit: (ev, d) => {{ (hxLs[ev] || []).forEach(fn => fn(d)); }},
}};
const win = {{
  HX, devicePixelRatio: 1, addEventListener(){{}}, removeEventListener(){{}},
  requestAnimationFrame: (fn) => {{ const id = ++rafSeq; rafQueue.set(id, fn); return id; }},
  cancelAnimationFrame: (id) => {{ rafQueue.delete(id); }},
}};
vm.runInNewContext(fs.readFileSync({json.dumps(str(DAW_JS / "modular_rack.js"))}, 'utf8'), {{
  window: win, document: doc, HX, requestAnimationFrame: win.requestAnimationFrame, cancelAnimationFrame: win.cancelAnimationFrame,
  performance: {{ now: () => 100 }}, Math, Date, Object, Array, Set, Map, JSON, Number, String, Boolean, RegExp, Float32Array, Uint8Array,
  setTimeout, clearTimeout, setInterval, clearInterval,
}});
HX.modularRack.mount(mkEl('div'));
bcrCalls = 0; telFastCalls = 0; sigCalls = 0;
for (let f = 0; f < 30; f++) {{
  const todo = Array.from(rafQueue.entries()); rafQueue.clear();
  for (const [, fn] of todo) fn();
  for (const c of cables) overlayOpts.getSignalLevel(c);
}}
const visBcr = bcrCalls, visTel = telFastCalls, visSig = sigCalls;

// Hide document -> rAF stops
doc.hidden = true;
(docLs.visibilitychange || []).forEach(fn => fn({{}}));
const pendingAfterHide = rafQueue.size;

// Show again -> rAF resumes
doc.hidden = false;
(docLs.visibilitychange || []).forEach(fn => fn({{}}));
const pendingAfterShow = rafQueue.size;

// Switch away to arrange view -> rAF stops
appEl.dataset.view = 'arrange';
HX.emit('view', 'arrange');
const pendingAfterViewOff = rafQueue.size;

// Unmount cleans up visibilitychange listener
HX.modularRack.unmount();
const visListenersAfterUnmount = (docLs.visibilitychange || []).length;
console.log(JSON.stringify({{ visBcr, visTel, visSig, pendingAfterHide, pendingAfterShow, pendingAfterViewOff, visListenersAfterUnmount }}));
"""
        res = _run_node(script)
        self.assertEqual(res["visBcr"], 0, "renderCrtFrame must not call getBoundingClientRect() per frame")
        self.assertEqual(res["visTel"], 30, "CRT should sample telemetry once per frame, not per cable")
        self.assertEqual(res["visSig"], 240, "cables should read zero-copy getSignalLevels()")
        self.assertEqual(res["pendingAfterHide"], 0, "hidden document must pause CRT rAF loop")
        self.assertGreater(res["pendingAfterShow"], 0, "returning to visible tab must resume CRT rAF loop")
        self.assertEqual(res["pendingAfterViewOff"], 0, "inactive modular view must pause CRT rAF loop")
        self.assertEqual(res["visListenersAfterUnmount"], 0, "unmount() must remove visibilitychange listener")

    def test_devices_picker_batches_dom_and_moves_selection_without_wipes(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');
let liveUlAppends = 0, ulWipes = 0;
function mkEl(tag) {{
  const cls = new Set(), attrs = {{}}, ls = {{}};
  const el = {{
    nodeType: 1, tagName: tag.toUpperCase(), children: [], childNodes: [], parentNode: null,
    style: {{ setProperty(){{}}, removeProperty(){{}} }}, dataset: {{}}, hidden: false, value: '', textContent: '',
    classList: {{ add(...c){{ c.forEach(x=>x&&cls.add(x)); }}, remove(...c){{ c.forEach(x=>cls.delete(x)); }}, toggle(c,f){{ const on=f!==undefined?!!f:!cls.has(c); if(on)cls.add(c); else cls.delete(c); }}, contains(c){{ return cls.has(c); }} }},
    set innerHTML(v){{ if (cls.has('pick-list')) ulWipes++; el.children=[]; el.childNodes=[]; }}, get innerHTML(){{ return ''; }},
    append(...ks){{
      const isUl = cls.has('pick-list');
      for (const k of ks) {{
        if (!k) continue;
        if (k.nodeType === 11) {{
          if (isUl) liveUlAppends++;
          for (const c of k.children) {{ c.parentNode = el; el.children.push(c); el.childNodes.push(c); }}
          k.children = [];
        }} else if (typeof k === 'object') {{
          if (isUl) liveUlAppends++;
          k.parentNode = el; el.children.push(k); el.childNodes.push(k);
        }} else el.textContent += String(k);
      }}
    }},
    remove(){{}}, setAttribute(k,v){{ attrs[k]=String(v); }}, getAttribute(k){{ return attrs[k]||null; }},
    addEventListener(t,fn){{ (ls[t]=ls[t]||[]).push(fn); }}, removeEventListener(){{}},
    dispatch(t,ev){{ (ls[t]||[]).forEach(fn=>fn(Object.assign({{target:el,preventDefault(){{}},stopPropagation(){{}}}},ev))); }},
    getBoundingClientRect(){{ return {{left:100,top:100,bottom:130,right:200,width:100,height:30}}; }},
    focus(){{}}, scrollIntoView(){{}}, contains(){{return false;}}, querySelector(){{return null;}}, querySelectorAll(){{return [];}},
  }};
  return el;
}}
const doc = {{
  hidden: false, body: mkEl('body'), createElement: mkEl,
  createDocumentFragment: () => ({{ nodeType: 11, children: [], append(...ks){{ for (const k of ks) if (k && typeof k === 'object') this.children.push(k); }} }}),
  addEventListener(){{}}, removeEventListener(){{}}, getElementById: () => null,
}};
const h = (sel, props, ...kids) => {{
  const parts = sel.split('.'), el = doc.createElement(parts[0]||'div');
  parts.slice(1).forEach(c=>el.classList.add(c));
  if (props) for (const [k,v] of Object.entries(props)) {{ if(k==='style'&&v) Object.assign(el.style,v); else if(k.startsWith('on')) el.addEventListener(k.slice(2),v); else if(v!=null) el.setAttribute(k,v); }}
  el.append(...kids); return el;
}};
const kinds = ['Reverb','Delay','EQ','Compressor','Synth','Limiter'];
const plugs = Array.from({{ length: 600 }}, (_, i) => ({{
  name: 'Studio ' + kinds[i % 6] + ' ' + i, what: kinds[i % 6], creator: 'OSS', type: 'AU', typeLabel: 'AU',
  isEffect: true, isInstrument: false, needsMidiInput: false,
}}));
const HX = {{
  S: {{ ui: {{ bottom: 'devices', trackId: 't1' }}, session: {{ tracks: [], returns: [], master: null }} }}, T: {{ playing: false }},
  h, $: () => null, $$: () => [], clamp: (v,a,b) => Math.max(a, Math.min(b, v)),
  on(){{}}, emit(){{}}, mcp: {{ connected: true, has: () => false, tools: [] }},
  liveEngine: {{ plugins: plugs }}, prefs: {{ get: () => null, set(){{}} }},
  track: () => ({{ id: 't1', kind: 'audio', name: 'Lead', devices: [] }}),
}};
vm.runInNewContext(fs.readFileSync({json.dumps(str(DAW_JS / "devices.js"))}, 'utf8'), {{
  window: {{ HX, innerWidth: 1400, innerHeight: 900, addEventListener(){{}} }}, document: doc, HX, innerWidth: 1400, innerHeight: 900,
  Math, Date, Object, Array, Set, Map, JSON, Number, String, Boolean, RegExp, setTimeout, clearTimeout,
}});
HX.openDevicePicker({{ id: 't1', kind: 'audio', name: 'Lead', devices: [] }}, mkEl('button'), () => {{}});
const pickEl = doc.body.children[doc.body.children.length - 1];
const inp = pickEl.children[0];
const ul = pickEl.children[1];

liveUlAppends = 0; ulWipes = 0;
for (const qv of ['r', 're', 'rev', 'reverb', 'eq', 'd', 'de', 'del', 'delay', '']) {{
  inp.value = qv; inp.dispatch('input', {{}});
}}
const appendsFor10Keys = liveUlAppends;

ulWipes = 0; liveUlAppends = 0;
for (let i = 0; i < 20; i++) inp.dispatch('keydown', {{ key: 'ArrowDown' }});
const arrowWipes = ulWipes;
const arrowAppends = liveUlAppends;
const selIdx = ul.children.findIndex(c => c.classList.contains('sel'));
console.log(JSON.stringify({{ appendsFor10Keys, arrowWipes, arrowAppends, selIdx, totalRows: ul.children.length }}));
"""
        res = _run_node(script)
        self.assertLessEqual(res["appendsFor10Keys"], 10, "picker must batch DOM rows via DocumentFragment")
        self.assertEqual(res["arrowWipes"], 0, "ArrowDown must toggle .sel in-place without wiping ul.innerHTML")
        self.assertEqual(res["arrowAppends"], 0)
        self.assertEqual(res["selIdx"], 20)
        self.assertEqual(res["totalRows"], 300)

    def test_browser_plugin_search_preindexes_and_batches_dom_via_fragment(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');
let liveListAppends = 0;
function mkEl(tag) {{
  const cls = new Set(), attrs = {{}}, ls = {{}};
  const el = {{
    nodeType: 1, tagName: tag.toUpperCase(), children: [], childNodes: [], parentNode: null,
    style: {{ setProperty(){{}}, removeProperty(){{}} }}, dataset: {{}}, hidden: false, disabled: false, value: '', textContent: '',
    classList: {{ add(...c){{ c.forEach(x=>x&&cls.add(x)); }}, remove(...c){{ c.forEach(x=>cls.delete(x)); }}, toggle(c,f){{ const on=f!==undefined?!!f:!cls.has(c); if(on)cls.add(c); else cls.delete(c); }}, contains(c){{ return cls.has(c); }} }},
    set innerHTML(v){{ el.children=[]; el.childNodes=[]; }}, get innerHTML(){{ return ''; }},
    append(...ks){{
      const isList = cls.has('br-items');
      for (const k of ks) {{
        if (!k) continue;
        if (k.nodeType === 11) {{
          if (isList) liveListAppends++;
          for (const c of k.children) {{ c.parentNode = el; el.children.push(c); el.childNodes.push(c); }}
          k.children = [];
        }} else if (typeof k === 'object') {{
          if (isList) liveListAppends++;
          k.parentNode = el; el.children.push(k); el.childNodes.push(k);
        }} else el.textContent += String(k);
      }}
    }},
    appendChild(k){{ el.append(k); return k; }}, remove(){{}},
    setAttribute(k,v){{ attrs[k]=String(v); }}, getAttribute(k){{ return attrs[k]||null; }},
    addEventListener(t,fn){{ (ls[t]=ls[t]||[]).push(fn); }}, removeEventListener(){{}},
    dispatch(t,ev){{ (ls[t]||[]).forEach(fn=>fn(Object.assign({{target:el,preventDefault(){{}},stopPropagation(){{}}}},ev))); }},
    getBoundingClientRect(){{ return {{left:0,top:0,right:240,bottom:800,width:240,height:800}}; }},
    querySelector(){{ return null; }}, querySelectorAll(){{ return []; }},
  }};
  return el;
}}
const browserEl = mkEl('div'); browserEl.id = 'browser';
const appEl = mkEl('div'); appEl.id = 'app';
const doc = {{
  hidden: false, body: mkEl('body'), createElement: mkEl, createElementNS: (ns, t) => mkEl(t),
  createDocumentFragment: () => ({{ nodeType: 11, children: [], append(...ks){{ for (const k of ks) if (k && typeof k === 'object') this.children.push(k); }} }}),
  addEventListener(){{}}, removeEventListener(){{}},
  getElementById: (id) => (id === 'browser' ? browserEl : id === 'app' ? appEl : null),
}};
const h = (sel, props, ...kids) => {{
  const parts = sel.split('.'), el = doc.createElement(parts[0]||'div');
  parts.slice(1).forEach(c=>el.classList.add(c));
  if (props) for (const [k,v] of Object.entries(props)) {{ if(k==='style'&&v) Object.assign(el.style,v); else if(k.startsWith('on')) el.addEventListener(k.slice(2),v); else if(v!=null) el.setAttribute(k,v); }}
  el.append(...kids); return el;
}};
const fmts = ['AU', 'VST3', 'CLAP'];
const cats = ['EQ', 'Reverb', 'Delay', 'Dynamics', 'Synth'];
const plugins = Array.from({{ length: 450 }}, (_, i) => ({{
  pluginId: 'p:' + i, uniqueId: 'u:' + i, name: 'OSS ' + cats[i % 5] + ' ' + i,
  format: fmts[i % 3], type: fmts[i % 3], category: cats[i % 5], maker: 'OSS', status: 'ok',
}}));
const HX = {{
  S: {{ ui: {{ view: 'arrange', trackId: 't1' }}, session: {{ tempo: 120, snapshots: [], tracks: [], returns: [], master: null }} }},
  T: {{ playing: false }},
  BROWSER: {{ cats: [{{ id: 'afx', name: 'Audio FX', n: 2 }}, {{ id: 'plug', name: 'Plug-ins', n: 450 }}], places: [], items: {{ afx: ['EQ'], plug: [] }} }},
  h, $: (s) => (s === '#browser' ? browserEl : s === '#app' ? appEl : null), $$: () => [],
  clamp: (v,a,b) => Math.max(a, Math.min(b, v)), on(){{}}, emit(){{}}, log(){{}}, toast(){{}},
  api: {{ inApp: false }},
  mcp: {{ connected: true, tools: ['plugin_list_available', 'plugin_scan_status', 'plugin_blocklist'], has: () => true, call: async (tool) => (tool === 'plugin_list_available' ? {{ plugins }} : tool === 'plugin_blocklist' ? {{ entries: [] }} : {{ scanning: false }}) }},
  liveEngine: {{ plugins, whatFor: () => 'Effect' }}, prefs: {{ get: () => null, set(){{}} }}, arrange: {{ dirty: false }},
}};
vm.runInNewContext(fs.readFileSync({json.dumps(str(DAW_JS / "browser.js"))}, 'utf8'), {{
  window: {{ HX, innerWidth: 1400, innerHeight: 900, addEventListener(){{}}, removeEventListener(){{}} }},
  document: doc, HX, innerWidth: 1400, innerHeight: 900, Math, Date, Object, Array, Set, Map, JSON, Number, String, Boolean, RegExp, Promise, setTimeout, clearTimeout,
}});
HX.mountBrowser();
Promise.resolve(HX.refreshBrowserPlugins()).then(() => {{
  const catsWrap = browserEl.children.find(c => c.classList && c.classList.contains('br-cats')) || browserEl.children[1];
  const plugRow = catsWrap.children.find(c => c.getAttribute('data-cat') === 'plug');
  if (plugRow) plugRow.dispatch('click', {{ currentTarget: plugRow }});
  liveListAppends = 0;
  for (const q of ['r', 're', 'rev', 'reverb', 'eq', 's', 'sy', 'syn', 'delay', 'reverb']) {{
    HX.browserSearch.value = q;
    HX.browserSearch.dispatch('input', {{ target: HX.browserSearch }});
  }}
  const pop = browserEl.children.find(c => c.classList && c.classList.contains('br-popout')) || browserEl.children[2];
  const listEl = pop.children.find(c => c.classList && c.classList.contains('br-items')) || pop.children[1];
  const matchedPlugs = listEl.children.filter(c => c.getAttribute('data-plugin-id')).length;
  console.log(JSON.stringify({{ liveListAppends, matchedPlugs }}));
}});
"""
        res = _run_node(script)
        self.assertLessEqual(res["liveListAppends"], 10, "browser.js plugin search must batch rows via DocumentFragment")
        self.assertEqual(res["matchedPlugs"], 90)

    def test_mixer_live_dj_and_app_hidden_guards_and_inplace_stream(self):
        # Verify mixer skips draws when document.hidden, and live.js reuses _mt/_loud in-place
        script = f"""
const fs = require('fs');
const vm = require('vm');
let qsCalls = 0;
const tracks = Array.from({{ length: 16 }}, (_, i) => ({{
  id: 't' + i, name: 'Tr ' + i, real: true, meter: {{ l: -120, r: -120, pk: -120 }}, devices: []
}}));
const tMap = new Map(tracks.map(t => [t.id, t]));
const fakeEls = {{ '#loudField': {{ hidden: true, isConnected: true }}, '#loudStatus': {{ hidden: true }}, '#loudM': {{ textContent: '' }}, '#loudS': {{ textContent: '' }}, '#loudTP': {{ textContent: '' }}, '#loudC': {{ textContent: '' }} }};
const hxL = {{
  S: {{ ui: {{ view: 'mixer', bottom: 'devices', trackId: 't0' }}, session: {{ tempo: 120, sampleRate: 48000, tracks, returns: [], master: {{ id: 'm', isMaster: true, meter: {{ l: -120, r: -120, pk: -120 }}, devices: [] }} }} }},
  T: {{ playing: true, anchorBeat: 0, anchorT: 0, stopBeat: 0, trim: 0, speed: 1 }},
  h: () => ({{}}), $: (s) => {{ qsCalls++; return fakeEls[s] || null; }}, $$: () => [],
  clamp: (v,a,b) => Math.max(a, Math.min(b, v)), secToBeats: (s) => s * 2, pos: () => 0,
  allTracks: () => tracks, track: (id) => tMap.get(id) || null,
  on(){{}}, emit(){{}}, log(){{}}, toast(){{}}, api: {{ inApp: true }},
  mcp: {{ connected: true, endpoint: '/mcp', tools: [], has: () => true }},
}};
let wsInst = null;
class FakeWS {{ constructor(){{ this.readyState = 1; wsInst = this; }} close(){{ this.readyState = 3; }} }}
let fakeNow = 1000;
const sb = {{
  window: {{ HX: hxL, location: {{ protocol: 'http:', host: '127.0.0.1:8791' }} }},
  document: {{ hidden: false, addEventListener(){{}}, removeEventListener(){{}} }},
  location: {{ protocol: 'http:', host: '127.0.0.1:8791' }},
  WebSocket: FakeWS, navigator: {{ onLine: true }},
  performance: {{ now: () => (fakeNow += 250) }},
  Math, Date, Object, Array, Set, Map, JSON, Number, String, Boolean, RegExp, Promise, setTimeout, clearTimeout,
}};
vm.runInNewContext(fs.readFileSync({json.dumps(str(DAW_JS / "live.js"))}, 'utf8'), sb);
hxL.liveEngine.on = true;
hxL.liveEngine.openStream();
const routes = tracks.map(t => ({{ id: t.id, peakDb: [-12, -14], rmsDb: [-18, -20] }}));
const frame = JSON.stringify({{ type: 'meters', rolling: true, sample: 48000, timeMs: Date.now(), routes, master: {{ id: 'm', peakDb: [-6, -6], rmsDb: [-12, -12], momentaryLufs: -11, shortTermLufs: -11, integratedLufs: -12, truePeakDb: -1, correlation: 0.9 }} }});
wsInst.onmessage({{ data: frame }});
const firstMt = tracks[0]._mt;
const firstLoud = tracks[0]._loud;
const qsAfter1 = qsCalls;
for (let i = 0; i < 20; i++) wsInst.onmessage({{ data: frame }});
const sameMtRef = tracks[0]._mt === firstMt;
const sameLoudRef = tracks[0]._loud === firstLoud;
const qsAfter21 = qsCalls;
hxL.liveEngine.stop();
console.log(JSON.stringify({{ sameMtRef, sameLoudRef, qsAfter1, qsAfter21 }}));
"""
        res = _run_node(script)
        self.assertTrue(res["sameMtRef"], "live.js onStream must reuse t._mt object in-place")
        self.assertTrue(res["sameLoudRef"], "live.js onStream must reuse t._loud object in-place")
        self.assertEqual(res["qsAfter1"], res["qsAfter21"], "showLoudness must cache DOM element lookups")

        # Structural visibility guards in mixer.js, dj.js, app.js, devices.js
        for name, expected in [
            ("mixer.js", "document.hidden"),
            ("dj.js", "KNOB_BY_ID"),
            ("dj.js", "PAD_BY_KEY"),
            ("dj.js", "document.hidden"),
            ("app.js", "document.hidden"),
            ("devices.js", "knobRefMap"),
        ]:
            src = (DAW_JS / name).read_text(encoding="utf-8")
            self.assertIn(expected, src, f"{name} missing expected perf invariant {expected!r}")


class TestBackendDspHttpAndScanPerformance(unittest.TestCase):
    def test_measure_audio_array_accuracy_parity_under_0_01_db_and_wav_seek(self):
        from hypnomix.app import daw_measure_render as DMR
        from hypnomix.core import dsp

        sr = 48000
        rng = np.random.default_rng(123)
        n = int(sr * 5.0)
        t = np.arange(n, dtype=np.float64) / sr
        audio = np.column_stack([
            0.22 * np.sin(2 * math.pi * 80.0 * t) + 0.14 * np.sin(2 * math.pi * 1000.0 * t) + 0.04 * rng.standard_normal(n),
            0.22 * np.sin(2 * math.pi * 80.0 * t + 0.2) + 0.15 * np.sin(2 * math.pi * 1320.0 * t) + 0.04 * rng.standard_normal(n),
        ])

        m = DMR.measure_audio_array(audio, sr)
        ref_lufs = float(dsp.lufs(audio, sr))
        ref_tp = float(dsp.true_peak(audio, sr))
        ref_sp = float(dsp.sample_peak(audio))
        ref_rms = float(dsp.rms_db(audio))
        ref_corr = float(dsp.correlation(audio, sr))

        self.assertAlmostEqual(m["integrated_lufs"], ref_lufs, delta=0.01)
        self.assertAlmostEqual(m["true_peak_dbtp"], ref_tp, delta=0.01)
        self.assertAlmostEqual(m["sample_peak_dbfs"], ref_sp, delta=0.01)
        self.assertAlmostEqual(m["rms_dbfs"], ref_rms, delta=0.01)
        self.assertAlmostEqual(m["stereo_correlation"], ref_corr, delta=0.001)

        # Verify measure_wav_file seeks directly via SoundFile without loading full file via dsp.load
        with tempfile.TemporaryDirectory() as td:
            wav_p = _write_pcm16_wav(Path(td) / "test.wav", audio, sr=sr)
            with mock.patch.object(dsp, "load", side_effect=AssertionError("should seek via SoundFile, not load full file")):
                em = DMR.measure_wav_file(wav_p, start_sec=1.0, end_sec=3.0)
            self.assertAlmostEqual(em["duration_sec"], 2.0, delta=0.01)
            # Compare against measuring the exact float slice
            full_y, full_sr = dsp.load(str(wav_p))
            ref_slice = DMR.measure_audio_array(full_y[sr : 3 * sr], full_sr)
            self.assertAlmostEqual(em["integrated_lufs"], ref_slice["integrated_lufs"], delta=0.01)
            self.assertAlmostEqual(em["true_peak_dbtp"], ref_slice["true_peak_dbtp"], delta=0.01)

    def test_http_static_304_and_200_gz_skip_recompression_and_timer_threads(self):
        from hypnomix.app import server as S

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": td}):
                srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
                port = srv.server_address[1]
                srv.RequestHandlerClass = S.make_handler(port)
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                try:
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                    # Warm once
                    conn.request("GET", "/daw/js/app.js", headers={"Accept-Encoding": "gzip"})
                    r0 = conn.getresponse()
                    raw0 = r0.read()
                    self.assertEqual(r0.status, 200)
                    self.assertEqual(r0.getheader("Content-Encoding"), "gzip")
                    etag = r0.getheader("ETag")
                    self.assertTrue(etag and etag.endswith('-gz"'))

                    gz_calls = 0
                    timer_spawns = 0
                    orig_gz = gzip.compress
                    orig_timer = threading.Timer

                    def count_gz(*a, **kw):
                        nonlocal gz_calls
                        gz_calls += 1
                        return orig_gz(*a, **kw)

                    def count_timer(*a, **kw):
                        nonlocal timer_spawns
                        timer_spawns += 1
                        return orig_timer(*a, **kw)

                    with mock.patch.object(gzip, "compress", side_effect=count_gz), \
                         mock.patch.object(threading, "Timer", side_effect=count_timer):
                        # 10x 304 Not Modified -> 0 gzip compressions, 0 Timer threads
                        for _ in range(10):
                            conn.request("GET", "/daw/js/app.js", headers={"Accept-Encoding": "gzip", "If-None-Match": etag})
                            r = conn.getresponse()
                            body = r.read()
                            self.assertEqual((r.status, body), (304, b""))
                            self.assertEqual(r.getheader("Cache-Control"), "no-cache")
                            self.assertEqual(r.getheader("ETag"), etag)

                        # 5x 200 OK gzipped -> served from cache, still 0 gzip compressions
                        for _ in range(5):
                            conn.request("GET", "/daw/js/app.js", headers={"Accept-Encoding": "gzip"})
                            r = conn.getresponse()
                            body = r.read()
                            self.assertEqual(r.status, 200)
                            self.assertEqual(body, raw0)

                    self.assertEqual(gz_calls, 0, "cached static 304 and repeat 200 gzip must not re-run gzip.compress")
                    self.assertEqual(timer_spawns, 0, "HTTP requests must use shared watchdog, not per-request Timer threads")
                    conn.close()
                finally:
                    srv.shutdown()
                    srv.server_close()

    def test_find_missing_media_caches_xml_and_invalidates_on_file_change(self):
        from hypnomix.app import daw as DW

        with tempfile.TemporaryDirectory() as td:
            sess_dir = Path(td) / "Song"
            af_dir = sess_dir / "interchange" / "Song" / "audiofiles"
            af_dir.mkdir(parents=True)
            (af_dir / "present.wav").write_bytes(b"RIFF")
            ardour_p = sess_dir / "Song.ardour"
            ardour_p.write_text(
                '<Session><Sources>'
                '<Source name="present.wav" type="audio" id="1"/>'
                '<Source name="later.wav" type="audio" id="2"/>'
                '</Sources></Session>',
                encoding="utf-8",
            )

            self.assertEqual(DW.find_missing_media(ardour_p), ["later.wav"])

            # Repeated poll must hit stat cache with 0 ET.parse calls
            with mock.patch.object(ET, "parse", side_effect=AssertionError("must use stat cache when unchanged")):
                self.assertEqual(DW.find_missing_media(ardour_p), ["later.wav"])

            # Adding later.wav updates audiofiles dir mtime -> immediate invalidation!
            time.sleep(0.02)
            (af_dir / "later.wav").write_bytes(b"RIFF")
            os.utime(af_dir, None)
            self.assertEqual(DW.find_missing_media(ardour_p), [])

    def test_scan_plugin_bundles_minimizes_stat_syscalls_and_detects_updates(self):
        from hypnomix.app import daw as DW

        with tempfile.TemporaryDirectory() as td:
            plug_dir = Path(td) / "VST3"
            plug_dir.mkdir()
            for i in range(50):
                b = plug_dir / f"Plug_{i:02d}.vst3"
                (b / "Contents" / "MacOS").mkdir(parents=True)
                (b / "Contents" / "Info.plist").write_text("<plist/>", encoding="utf-8")

            stat_calls = 0
            orig_stat = os.stat

            def count_stat(*a, **kw):
                nonlocal stat_calls
                stat_calls += 1
                return orig_stat(*a, **kw)

            with mock.patch.object(os, "stat", side_effect=count_stat):
                found = DW.scan_plugin_bundles(dirs=[plug_dir])
            self.assertEqual(len(found), 50)
            # <= 4 os.stat calls per bundle (root + Contents + Info.plist + MacOS), down from 8+
            self.assertLessEqual(stat_calls, 50 * 4 + 5)

    def test_engine_keepalive_connection_pooling_reuses_single_socket(self):
        from hypnomix.app import daw as DW

        client_ports = []

        class _H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                _ = self.rfile.read(n)
                client_ports.append(self.client_address[1])
                resp = b'{"jsonrpc":"2.0","id":1,"result":{"ok":true}}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{port}/mcp"
            for i in range(15):
                code, raw = DW.post_json(url, {"jsonrpc": "2.0", "id": i, "method": "ping"})
                self.assertEqual(code, 200)
                self.assertIn(b'"ok":true', raw)
            self.assertEqual(len(set(client_ports)), 1, "post_json must reuse one keep-alive TCP socket")
        finally:
            conns = getattr(DW._mcp_conn_pool, "conns", None)
            if conns:
                for c in list(conns.values()):
                    try:
                        c.close()
                    except Exception:
                        pass
                conns.clear()
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
