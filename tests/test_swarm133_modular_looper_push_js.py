"""Runtime regression tests for Wave 2 Modular Rack, 32-Track Looper, and Controller Companion / Bridge fixes.

Runs the real browser JS modules inside isolated Node.js VMs with spec-accurate
WebAudio / IndexedDB / DOM mocks. Uses pure stdlib unittest (no third-party deps).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"
MODULAR_AUDIO_JS = DAW_JS / "modular_audio.js"
MODULAR_RACK_JS = DAW_JS / "modular_rack.js"
LOOPER_AUDIO_JS = DAW_JS / "looper_audio.js"
LOOPER_WORKLET_JS = DAW_JS / "looper_worklet.js"
LOOPER_VIEW_JS = DAW_JS / "looper_view.js"
CONTROLLER_COMPANION_JS = DAW_JS / "controller_companion.js"
PUSH_BRIDGE_JS = DAW_JS / "push_bridge.js"
NODE = shutil.which("node")


def _run_node(script: str) -> dict:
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


def _modular_audio_node(body: str) -> dict:
    script = f"""
const fs = require('fs');
const vm = require('vm');

function makeAudioParam(owner, name, initial) {{
  let cur = initial === undefined ? 0 : initial;
  const events = [];
  return {{
    _owner: owner,
    _name: name,
    _events: events,
    get value() {{ return cur; }},
    set value(v) {{ cur = v; events.push({{ op: 'set', v }}); }},
    setValueAtTime(v, t) {{ cur = v; events.push({{ op: 'setValueAtTime', v, t }}); }},
    linearRampToValueAtTime(v, t) {{ cur = v; events.push({{ op: 'linearRamp', v, t }}); }},
    exponentialRampToValueAtTime(v, t) {{
      if (v <= 0 || cur <= 0 || (v > 0 && cur < 0) || (v < 0 && cur > 0)) {{
        throw new RangeError('WebAudio spec violation: exponentialRampToValueAtTime from ' + cur + ' to ' + v + ' on ' + owner._kind + '.' + name);
      }}
      cur = v;
      events.push({{ op: 'expRamp', v, t }});
    }},
    setTargetAtTime(v, t, tc) {{ cur = v; events.push({{ op: 'setTarget', v, t, tc }}); }},
    cancelScheduledValues(t) {{ events.push({{ op: 'cancel', t }}); }},
  }};
}}

let nodeSeq = 0;
const createdContexts = [];

class MockAudioContext {{
  constructor() {{
    this.sampleRate = 48000;
    this.currentTime = 1.0;
    this.state = 'running';
    this.nodes = [];
    this.startedSources = [];
    this.destination = this._mkNode('Destination');
    createdContexts.push(this);
  }}
  _mkNode(kind) {{
    const n = {{
      _id: ++nodeSeq,
      _kind: kind,
      _outs: new Set(),
      _started: false,
      _stopped: false,
      connect(dest) {{
        n._outs.add(dest);
        return dest;
      }},
      disconnect(dest) {{
        if (dest !== undefined) n._outs.delete(dest);
        else n._outs.clear();
      }},
    }};
    this.nodes.push(n);
    return n;
  }}
  createGain() {{
    const n = this._mkNode('Gain');
    n.gain = makeAudioParam(n, 'gain', 1);
    return n;
  }}
  createOscillator() {{
    const n = this._mkNode('Oscillator');
    n.type = 'sine';
    n.frequency = makeAudioParam(n, 'frequency', 440);
    n.detune = makeAudioParam(n, 'detune', 0);
    n.start = () => {{ n._started = true; this.startedSources.push(n); }};
    n.stop = () => {{ n._stopped = true; }};
    return n;
  }}
  createConstantSource() {{
    const n = this._mkNode('ConstantSource');
    n.offset = makeAudioParam(n, 'offset', 1);
    n.start = () => {{ n._started = true; this.startedSources.push(n); }};
    n.stop = () => {{ n._stopped = true; }};
    return n;
  }}
  createBiquadFilter() {{
    const n = this._mkNode('BiquadFilter');
    n.type = 'lowpass';
    n.frequency = makeAudioParam(n, 'frequency', 1000);
    n.Q = makeAudioParam(n, 'Q', 1);
    return n;
  }}
  createWaveShaper() {{
    const n = this._mkNode('WaveShaper');
    n.curve = null;
    n.oversample = 'none';
    return n;
  }}
  createDelay(maxT) {{
    const n = this._mkNode('Delay');
    n.maxDelayTime = maxT || 1;
    n.delayTime = makeAudioParam(n, 'delayTime', 0);
    return n;
  }}
  createConvolver() {{
    const n = this._mkNode('Convolver');
    n.buffer = null;
    return n;
  }}
  createStereoPanner() {{
    const n = this._mkNode('StereoPanner');
    n.pan = makeAudioParam(n, 'pan', 0);
    return n;
  }}
  createChannelSplitter() {{ return this._mkNode('Splitter'); }}
  createChannelMerger() {{ return this._mkNode('Merger'); }}
  createAnalyser() {{
    const n = this._mkNode('Analyser');
    n.fftSize = 256;
    n.frequencyBinCount = 128;
    n.getFloatTimeDomainData = () => {{}};
    n.getByteFrequencyData = () => {{}};
    return n;
  }}
  createBuffer(ch, len, sr) {{
    const chans = Array.from({{ length: ch }}, () => new Float32Array(len));
    return {{
      numberOfChannels: ch,
      length: len,
      sampleRate: sr,
      duration: len / sr,
      getChannelData: (i) => chans[i],
    }};
  }}
  createBufferSource() {{
    const n = this._mkNode('BufferSource');
    n.buffer = null;
    n.start = () => {{ n._started = true; this.startedSources.push(n); }};
    n.stop = () => {{ n._stopped = true; }};
    return n;
  }}
  createDynamicsCompressor() {{
    const n = this._mkNode('Compressor');
    n.threshold = makeAudioParam(n, 'threshold', -24);
    n.knee = makeAudioParam(n, 'knee', 30);
    n.ratio = makeAudioParam(n, 'ratio', 12);
    n.attack = makeAudioParam(n, 'attack', 0.003);
    n.release = makeAudioParam(n, 'release', 0.25);
    return n;
  }}
  resume() {{ return Promise.resolve(); }}
  close() {{ this.state = 'closed'; return Promise.resolve(); }}
}}

function hasPath(start, target) {{
  const seen = new Set([start]);
  const q = [start];
  while (q.length) {{
    const cur = q.shift();
    if (cur === target) return true;
    const outs = cur && cur._outs ? Array.from(cur._outs) : [];
    for (const next of outs) {{
      const node = next && next._owner ? next._owner : next;
      if (node === target) return true;
      if (node && !seen.has(node)) {{
        seen.add(node);
        q.push(node);
      }}
    }}
  }}
  return false;
}}

let nextTimerId = 1;
const activeTimeouts = new Map();
const clearedTimeouts = [];
const sandbox = {{
  console, Math, JSON, Number, String, Boolean, Array, Object, Map, Set, Promise,
  Float32Array, Uint8Array, RegExp, Date, Error, RangeError,
  performance: {{ now: () => 1000 }},
  AudioContext: MockAudioContext,
  createdContexts,
  hasPath,
  activeTimeouts,
  clearedTimeouts,
  setTimeout(fn, ms) {{
    const id = nextTimerId++;
    activeTimeouts.set(id, {{ fn, ms }});
    return id;
  }},
  clearTimeout(id) {{
    if (activeTimeouts.has(id)) {{
      activeTimeouts.delete(id);
      clearedTimeouts.push(id);
    }}
  }},
  setInterval() {{ return 99999; }},
  clearInterval() {{}},
  localStorage: {{ getItem: () => null, setItem() {{}}, removeItem() {{}} }},
  HX: {{ S: {{ session: {{ tempo: 124 }} }}, on: () => () => {{}}, emit() {{}} }},
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(MODULAR_AUDIO_JS))}, 'utf8'), ctx, {{ filename: 'modular_audio.js' }});
const res = vm.runInContext(`(() => {{
{body}
}})()`, ctx);
process.stdout.write(JSON.stringify(res));
"""
    return _run_node(script)


@unittest.skipUnless(NODE, "Node.js required for JS runtime tests")
class TestModularAudioFixes(unittest.TestCase):
    def test_internal_links_preserved_after_start_and_cable_edits(self):
        res = _modular_audio_node("""
const ma = window.HX.modularAudio;
ma.init();
ma.loadPreset('hypnotic-acid-lead');
ma.startAudio();
const actx = createdContexts[0];

// Trigger kick in Preset 1: must reach destination via drumsMix -> mixer -> delay -> reverb -> crt -> destination
const beforeNodes = actx.nodes.length;
ma.triggerDrum('kick', 1.0);
const kickOsc1 = actx.nodes.slice(beforeNodes).find((n) => n._kind === 'Oscillator');
const kickReachesDestAfterStart = hasPath(kickOsc1, actx.destination);

// Patch adsr.inv_out -> vcf.cutoff_in, then add & remove an unrelated cable
const invCable = ma.addCable('adsr.inv_out', 'vcf.cutoff_in');
const extraCable = ma.addCable('lfo.bi_out', 'delay.fb_in');
ma.removeCable(extraCable.id);

// Find adsrInv (Gain with gain.value === -1) and adsrSrc (first ConstantSource created after lfoOffset)
const adsrInv = actx.nodes.find((n) => n._kind === 'Gain' && n.gain.value === -1);
const constSources = actx.nodes.filter((n) => n._kind === 'ConstantSource');
const adsrSrc = constSources.find((cs) => hasPath(cs, adsrInv));
const adsrInvReachesVcf = !!(adsrInv && Array.from(adsrInv._outs).length > 0);

// Trigger kick again after cable edits
const beforeNodes2 = actx.nodes.length;
ma.triggerDrum('kick', 1.0);
const kickOsc2 = actx.nodes.slice(beforeNodes2).find((n) => n._kind === 'Oscillator');
const kickReachesDestAfterEdits = hasPath(kickOsc2, actx.destination);

return {
  kickReachesDestAfterStart,
  kickReachesDestAfterEdits,
  hasAdsrSrcToInv: !!adsrSrc,
  adsrInvReachesVcf,
  invCableOk: !!invCable,
};
""")
        self.assertTrue(res["kickReachesDestAfterStart"], "Preset 1 kick must reach destination after startAudio()")
        self.assertTrue(res["kickReachesDestAfterEdits"], "Preset 1 kick must still reach destination after cable edits")
        self.assertTrue(res["hasAdsrSrcToInv"], "adsrSrc -> adsrInv internal link must stay intact")
        self.assertTrue(res["adsrInvReachesVcf"], "adsr.inv_out must drive patched destination")

    def test_delay_and_reverb_right_channel_respects_dry_wet_mix(self):
        res = _modular_audio_node("""
const ma = window.HX.modularAudio;
ma.init();
ma.clearCables();
ma.addCable('vco.main_out', 'delay.in_r');
ma.addCable('delay.out_r', 'reverb.in_r');
ma.addCable('reverb.out_r', 'crt.in_r');
ma.startAudio();
const actx = createdContexts[0];

// Set delay.mix = 0 and reverb.mix = 0 -> 100% dry on both L and R
ma.setParam('delay', 'mix', 0);
ma.setParam('reverb', 'mix', 0);

// Locate delayR (2nd Delay node of maxDelayTime 2.0) and delayDampR (BiquadFilter directly downstream of delayR)
const delays = actx.nodes.filter((n) => n._kind === 'Delay' && n.maxDelayTime === 2.0);
const delayL = delays[0];
const delayR = delays[1];
const delayDampL = Array.from(delayL._outs).find((n) => n._kind === 'BiquadFilter');
const delayDampR = Array.from(delayR._outs).find((n) => n._kind === 'BiquadFilter');

// delayInR is the Gain feeding delayR (not a feedback Gain); find upstream of delayR that also has another Gain out
const delayInR = actx.nodes.find((n) => n._kind === 'Gain' && n._outs.has(delayR) && n._id < delayL._id);
const delayOutR = Array.from(actx.nodes).find((n) => n._kind === 'Gain' && n._id > delayDampR._id && n._id < actx.nodes.find((x) => x._kind === 'Convolver')._id && Array.from(n._outs).some((o) => o._kind === 'Gain'));

// Check delayInR does NOT bypass dry gain straight to delayOutR
const delayInRDirectToOut = delayInR._outs.has(delayOutR);
const delayDryRNode = Array.from(delayInR._outs).find((n) => n._kind === 'Gain' && n._outs.has(delayOutR));

// Check delayDampR does NOT bypass wet gain straight to delayOutR
const delayDampRDirectToOut = delayDampR._outs.has(delayOutR);
const delayWetRNode = Array.from(delayDampR._outs).find((n) => n._kind === 'Gain' && n._outs.has(delayOutR));

const delayMix0DryR = delayDryRNode ? delayDryRNode.gain.value : null;
const delayMix0WetR = delayWetRNode ? delayWetRNode.gain.value : null;

ma.setParam('delay', 'mix', 0.6);
const delayMix60DryR = delayDryRNode ? delayDryRNode.gain.value : null;
const delayMix60WetR = delayWetRNode ? delayWetRNode.gain.value : null;

// Locate reverbPredelay (Delay with maxDelayTime 0.25) and reverbInR (second Gain feeding reverbPredelay)
const revPre = actx.nodes.find((n) => n._kind === 'Delay' && n.maxDelayTime === 0.25);
const revIns = actx.nodes.filter((n) => n._kind === 'Gain' && n._outs.has(revPre));
const revInR = revIns[1];
const revSplitter = actx.nodes.find((n) => n._kind === 'Splitter' && n._id > revPre._id);
const revOuts = Array.from(revSplitter._outs);
const revOutR = revOuts[1];
const revInRDirectToOut = revInR._outs.has(revOutR);
const revDryRNode = Array.from(revInR._outs).find((n) => n._kind === 'Gain' && n._outs.has(revOutR));
const revMix0DryR = revDryRNode ? revDryRNode.gain.value : null;
ma.setParam('reverb', 'mix', 0.8);
const revMix80DryR = revDryRNode ? revDryRNode.gain.value : null;

return {
  delayInRDirectToOut,
  delayDampRDirectToOut,
  delayMix0DryR,
  delayMix0WetR,
  delayMix60DryR,
  delayMix60WetR,
  revInRDirectToOut,
  revMix0DryR,
  revMix80DryR,
};
""")
        self.assertFalse(res["delayInRDirectToOut"], "delayInR must route through delayDryGainR")
        self.assertFalse(res["delayDampRDirectToOut"], "delayDampR must route through delayWetGainR")
        self.assertAlmostEqual(res["delayMix0DryR"], 1.0, places=4)
        self.assertAlmostEqual(res["delayMix0WetR"], 0.0, places=4)
        self.assertAlmostEqual(res["delayMix60DryR"], 0.7, places=4)
        self.assertAlmostEqual(res["delayMix60WetR"], 0.6, places=4)
        self.assertFalse(res["revInRDirectToOut"], "reverbInR must route through reverbDryGainR")
        self.assertAlmostEqual(res["revMix0DryR"], 1.0, places=4)
        self.assertAlmostEqual(res["revMix80DryR"], 0.6, places=4)

    def test_zero_delay_audio_feedback_cycles_rejected_and_delay_cycles_allowed(self):
        res = _modular_audio_node("""
const ma = window.HX.modularAudio;
ma.init();
ma.clearCables();

const c1 = ma.addCable('vcf.audio_out', 'mixer.in1');
const canCycle2 = ma.canConnect('mixer.out_l', 'vcf.audio_in');
const cycle2 = ma.addCable('mixer.out_l', 'vcf.audio_in');

const c2 = ma.addCable('vco.main_out', 'vcf.audio_in');
const cycle3 = ma.addCable('mixer.out_l', 'vco.fm_in');

// Delayed cycle through delay module MUST be allowed
const cToDelay = ma.addCable('mixer.out_l', 'delay.in_l');
const delayCycle = ma.addCable('delay.out_l', 'vcf.audio_in');

// Delayed cycle through reverb module MUST be allowed
ma.clearCables();
ma.addCable('vcf.audio_out', 'mixer.in1');
ma.addCable('mixer.out_l', 'reverb.in_l');
const reverbCycle = ma.addCable('reverb.out_l', 'vcf.audio_in');

return {
  c1Ok: !!c1,
  canCycle2,
  cycle2,
  c2Ok: !!c2,
  cycle3,
  cToDelayOk: !!cToDelay,
  delayCycleOk: !!delayCycle,
  reverbCycleOk: !!reverbCycle,
};
""")
        self.assertTrue(res["c1Ok"])
        self.assertFalse(res["canCycle2"])
        self.assertIsNone(res["cycle2"])
        self.assertTrue(res["c2Ok"])
        self.assertIsNone(res["cycle3"])
        self.assertTrue(res["cToDelayOk"])
        self.assertTrue(res["delayCycleOk"])
        self.assertTrue(res["reverbCycleOk"])

    def test_trigger_drum_zero_level_no_exponential_ramp_from_zero(self):
        res = _modular_audio_node("""
const ma = window.HX.modularAudio;
ma.init();
ma.startAudio();
ma.setParam('drums', 'level', 0);
const errors = [];
for (const voice of ['kick', 'snare', 'hat']) {
  try {
    ma.triggerDrum(voice, 1.0);
  } catch (e) {
    errors.push(voice + ': ' + e.message);
  }
}
ma.setParam('drums', 'level', 0.85);
for (const voice of ['kick', 'snare', 'hat']) {
  try {
    ma.triggerDrum(voice, 1.0);
  } catch (e) {
    errors.push(voice + '@0.85: ' + e.message);
  }
}
return { errors };
""")
        self.assertEqual(res["errors"], [])

    def test_rebuild_vco_oscillators_no_fm_gain_connection_leak(self):
        res = _modular_audio_node("""
const ma = window.HX.modularAudio;
ma.init();
ma.startAudio();
const actx = createdContexts[0];
// vcoFmGain is the 3rd Gain created in buildAudioGraph (vcoMainGain, vcoSubGain, vcoFmGain)
const gains = actx.nodes.filter((n) => n._kind === 'Gain');
const vcoFmGain = gains[2];

ma.setParam('vco', 'unison', 1);
const c1 = vcoFmGain._outs.size;
ma.setParam('vco', 'unison', 5);
const c5 = vcoFmGain._outs.size;
ma.setParam('vco', 'wave', 'square');
ma.setParam('vco', 'detune', 22);
ma.setParam('vco', 'unison', 2);
const c2 = vcoFmGain._outs.size;

return { c1, c5, c2 };
""")
        self.assertEqual(res["c1"], 1)
        self.assertEqual(res["c5"], 5)
        self.assertEqual(res["c2"], 2)

    def test_load_state_deduplicates_duplicate_cable_ids(self):
        res = _modular_audio_node("""
const ma = window.HX.modularAudio;
ma.init();
ma.loadState({
  cables: [
    { id: 'dup', from: 'vco.main_out', to: 'vcf.audio_in' },
    { id: 'dup', from: 'vcf.audio_out', to: 'mixer.in1' },
    { id: 'dup', from: 'mixer.out_l', to: 'crt.in_l' },
  ],
});
const cables = ma.getCables();
const ids = cables.map((c) => c.id);
return { count: cables.length, uniqueCount: new Set(ids).size, ids };
""")
        self.assertEqual(res["count"], 3)
        self.assertEqual(res["uniqueCount"], 3)

    def test_stop_audio_stops_all_sources_clears_gate_timers_and_exports_panic(self):
        res = _modular_audio_node("""
const ma = window.HX.modularAudio;
ma.init();
ma.startAudio();
const actx = createdContexts[0];
ma.setPlaying(true);
const timeoutsDuringPlay = activeTimeouts.size;
ma.stopAudio();
const unstopped = actx.startedSources.filter((s) => !s._stopped).map((s) => s._kind + '#' + s._id);
const remainingAfterStop = activeTimeouts.size;

// Now test panic() & allNotesOff()
ma.startAudio();
ma.setPlaying(true);
ma.noteOn(60, 0.9);
ma.noteOn(64, 0.9);
const hasPanic = typeof ma.panic === 'function';
const hasAllNotesOff = typeof ma.allNotesOff === 'function';
if (hasPanic) ma.panic();
const tel = ma.getTelemetry();
return {
  timeoutsDuringPlay,
  unstopped,
  remainingAfterStop,
  hasPanic,
  hasAllNotesOff,
  playingAfterPanic: ma.isPlaying(),
  midiActiveAfterPanic: tel.midiActive,
  envValAfterPanic: tel.envVal,
  remainingAfterPanic: activeTimeouts.size,
};
""")
        self.assertGreaterEqual(res["timeoutsDuringPlay"], 2)
        self.assertEqual(res["unstopped"], [], "Every started Oscillator/ConstantSource must be stopped in stopAudio()")
        self.assertEqual(res["remainingAfterStop"], 0, "Pending gate/seq timers must be cleared in stopAudio()")
        self.assertTrue(res["hasPanic"])
        self.assertTrue(res["hasAllNotesOff"])
        self.assertFalse(res["playingAfterPanic"])
        self.assertFalse(res["midiActiveAfterPanic"])
        self.assertEqual(res["envValAfterPanic"], 0)
        self.assertEqual(res["remainingAfterPanic"], 0)


@unittest.skipUnless(NODE, "Node.js required for JS runtime tests")
class TestModularRackKeyboardFixes(unittest.TestCase):
    def test_modular_keydown_respects_default_prevented_and_stops_immediate_propagation(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');

function makeClassList() {{
  const s = new Set();
  return {{
    add(...xs) {{ xs.forEach((x) => x && s.add(x)); }},
    remove(...xs) {{ xs.forEach((x) => s.delete(x)); }},
    toggle(x, f) {{ const on = f !== undefined ? !!f : !s.has(x); if (on) s.add(x); else s.delete(x); return on; }},
    contains(x) {{ return s.has(x); }},
  }};
}}
function makeEl(tag) {{
  const attrs = {{}};
  const listeners = {{}};
  const el = {{
    nodeType: 1,
    tagName: String(tag || 'DIV').toUpperCase(),
    children: [],
    childNodes: [],
    parentNode: null,
    textContent: '',
    value: '',
    hidden: false,
    disabled: false,
    clientWidth: 200,
    clientHeight: 100,
    width: 200,
    height: 100,
    classList: makeClassList(),
    style: new Proxy({{}}, {{ get: (t, k) => k === 'setProperty' ? () => {{}} : (t[k] || ''), set: (t, k, v) => {{ t[k] = v; return true; }} }}),
    get firstChild() {{ return el.children[0] || null; }},
    get isConnected() {{ return true; }},
    append(...kids) {{ kids.flat().forEach((k) => {{ if (k && typeof k === 'object') {{ k.parentNode = el; el.children.push(k); el.childNodes.push(k); }} }}); }},
    removeChild(c) {{ const i = el.children.indexOf(c); if (i >= 0) {{ el.children.splice(i, 1); el.childNodes.splice(i, 1); }} }},
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    getAttribute(k) {{ return k in attrs ? attrs[k] : null; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{ if (listeners[ev]) listeners[ev] = listeners[ev].filter((f) => f !== fn); }},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: 200, height: 100 }}; }},
    getContext() {{ return new Proxy({{}}, {{ get: () => () => {{}} }}); }},
    querySelectorAll() {{ return []; }},
    querySelector() {{ return null; }},
  }};
  return el;
}}

const docListeners = {{}};
const appEl = makeEl('div');
appEl.dataset = {{ view: 'modular' }};
const doc = {{
  hidden: false,
  body: makeEl('body'),
  documentElement: {{ nodeType: 1, getAttribute: () => 'dark', children: [] }},
  createElement: makeEl,
  createElementNS: (_, t) => makeEl(t),
  createTextNode: (t) => ({{ nodeType: 3, textContent: String(t) }}),
  getElementById: (id) => (id === 'app' ? appEl : null),
  addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
  removeEventListener: (ev, fn) => {{ if (docListeners[ev]) docListeners[ev] = docListeners[ev].filter((f) => f !== fn); }},
}};

const noteOns = [];
let undoCount = 0;
let redoCount = 0;
const curState = {{
  presetId: 'p1',
  modules: {{ seq: {{ bpm: 120, sync: false, rate: '1/16', swing: 0, gateLen: 0.5, root: 0, scale: 'minor' }}, vco: {{}}, lfo: {{}}, adsr: {{}}, vcf: {{}}, drums: {{}}, delay: {{}}, reverb: {{}}, mixer: {{}}, crt: {{}} }},
  steps: Array.from({{ length: 16 }}, () => ({{ note: 48, gate: true, accent: false, slide: false }})),
  cables: [],
}};

const sandbox = {{
  console, Math, JSON, Number, String, Boolean, Array, Object, Map, Set, Promise, Float32Array, Uint8Array, RegExp, Date,
  document: doc,
  requestAnimationFrame: () => 1,
  cancelAnimationFrame: () => {{}},
  setTimeout: () => 1,
  realSetTimeout: setTimeout,
  clearTimeout: () => {{}},
  setInterval: () => 1,
  clearInterval: () => {{}},
  addEventListener: () => {{}},
  removeEventListener: () => {{}},
  localStorage: {{ getItem: () => null, setItem() {{}}, removeItem() {{}} }},
  HX: {{
    S: {{ ui: {{ view: 'modular' }}, session: {{ tempo: 120 }} }},
    on: () => () => {{}},
    emit() {{}},
    modularAudio: {{
      init() {{}},
      getState: () => JSON.parse(JSON.stringify(curState)),
      loadState() {{ return true; }},
      getAllPresets: () => [],
      getTelemetry: () => ({{ running: false, playing: false, scope: [], fft: [], signalLevels: {{}} }}),
      getFilterResponse: () => [0, 0, 0, 0],
      on: () => () => {{}},
      off() {{}},
      noteOn: (m) => {{ noteOns.push(m); }},
      noteOff: () => {{}},
    }},
    modularCables: {{
      createHistory() {{
        return {{
          push() {{}},
          undo() {{ undoCount += 1; return curState; }},
          redo() {{ redoCount += 1; return curState; }},
          canUndo: () => true,
          canRedo: () => true,
        }};
      }},
      createOverlay() {{ return {{ refresh() {{}}, destroy() {{}}, setOpacity() {{}}, setSlack() {{}} }}; }},
    }},
  }},
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(MODULAR_RACK_JS))}, 'utf8'), ctx, {{ filename: 'modular_rack.js' }});

const host = makeEl('div');
sandbox.HX.modularRack.mount(host);

let downstreamSawEvent = 0;
doc.addEventListener('keydown', () => {{ downstreamSawEvent += 1; }});

function fireKey(opts) {{
  let stoppedImm = false;
  let prevented = !!opts.defaultPrevented;
  const ev = Object.assign({{
    type: 'keydown',
    target: doc.body,
    preventDefault() {{ prevented = true; this.defaultPrevented = true; }},
    stopPropagation() {{}},
    stopImmediatePropagation() {{ stoppedImm = true; }},
    defaultPrevented: !!opts.defaultPrevented,
  }}, opts);
  for (const fn of (docListeners.keydown || []).slice()) {{
    fn(ev);
    if (stoppedImm) break;
  }}
  return {{ prevented, stoppedImm }};
}}

// 1. Pre-prevented Mod+Z must NOT trigger undo
fireKey({{ key: 'z', metaKey: true, defaultPrevented: true }});
const undoAfterPrevented = undoCount;
const downstreamBeforeUndo = downstreamSawEvent;

// 2. Normal Mod+Z must trigger undo ONCE and stop immediate propagation
const rUndo = fireKey({{ key: 'z', metaKey: true }});
const undoAfterNormal = undoCount;
const downstreamDeltaOnUndo = downstreamSawEvent - downstreamBeforeUndo;

// 3. Mod+Shift+Z triggers redo and stops immediate propagation
const rRedo = fireKey({{ key: 'z', metaKey: true, shiftKey: true }});
const redoAfterShiftZ = redoCount;

// 4. QWERTY audition KeyA triggers noteOn, prevents default, and stops immediate propagation
const rKeyA = fireKey({{ key: 'a', code: 'KeyA' }});
const rKeyZ = fireKey({{ key: 'z', code: 'KeyZ' }});

sandbox.HX.modularRack.unmount();

process.stdout.write(JSON.stringify({{
  undoAfterPrevented,
  undoAfterNormal,
  downstreamDeltaOnUndo,
  rUndo,
  rRedo,
  redoAfterShiftZ,
  rKeyA,
  rKeyZ,
  noteOnCount: noteOns.length,
  downstreamTotal: downstreamSawEvent,
}}));
"""
        res = _run_node(script)
        self.assertEqual(res["undoAfterPrevented"], 0, "defaultPrevented keydown must be ignored")
        self.assertEqual(res["undoAfterNormal"], 1)
        self.assertEqual(res["downstreamDeltaOnUndo"], 0, "stopImmediatePropagation must prevent duplicate handlers")
        self.assertTrue(res["rUndo"]["prevented"] and res["rUndo"]["stoppedImm"])
        self.assertTrue(res["rRedo"]["prevented"] and res["rRedo"]["stoppedImm"])
        self.assertEqual(res["redoAfterShiftZ"], 1)
        self.assertTrue(res["rKeyA"]["prevented"] and res["rKeyA"]["stoppedImm"])
        self.assertTrue(res["rKeyZ"]["prevented"] and res["rKeyZ"]["stoppedImm"])
        self.assertEqual(res["noteOnCount"], 1)
        self.assertEqual(res["downstreamTotal"], 1)  # Only the pre-prevented event reached downstream


@unittest.skipUnless(NODE, "Node.js required for JS runtime tests")
class TestLooperAudioWorkletViewFixes(unittest.TestCase):
    def _run_looper_audio(self, body: str) -> dict:
        script = f"""
const fs = require('fs');
const vm = require('vm');

function makeParam(initial) {{
  let v = initial === undefined ? 0 : initial;
  return {{
    get value() {{ return v; }},
    set value(x) {{ v = x; }},
    setValueAtTime(x) {{ v = x; }},
    linearRampToValueAtTime(x) {{ v = x; }},
    exponentialRampToValueAtTime(x) {{ v = x; }},
    setTargetAtTime(x) {{ v = x; }},
    cancelScheduledValues() {{}},
  }};
}}

let mockTime = 1.0;
const startedBufferSources = [];
const gainNodes = [];

class MockAudioContext {{
  constructor() {{
    this.sampleRate = 48000;
    this.state = 'running';
    this.destination = {{ connect() {{}} }};
  }}
  get currentTime() {{ return mockTime; }}
  createGain() {{
    const g = {{ gain: makeParam(1), connect() {{ return this; }}, disconnect() {{}} }};
    gainNodes.push(g);
    return g;
  }}
  createBiquadFilter() {{
    return {{ type: 'lowpass', frequency: makeParam(1000), Q: makeParam(1), gain: makeParam(0), connect() {{}}, disconnect() {{}} }};
  }}
  createDelay() {{ return {{ delayTime: makeParam(0.25), connect() {{}}, disconnect() {{}} }}; }}
  createWaveShaper() {{ return {{ curve: null, oversample: 'none', connect() {{}}, disconnect() {{}} }}; }}
  createDynamicsCompressor() {{ return {{ threshold: makeParam(-6), knee: makeParam(6), ratio: makeParam(4), attack: makeParam(0.003), release: makeParam(0.1), connect() {{}}, disconnect() {{}} }}; }}
  createConvolver() {{ return {{ buffer: null, connect() {{}}, disconnect() {{}} }}; }}
  createAnalyser() {{ return {{ fftSize: 256, getFloatTimeDomainData() {{}}, connect() {{}}, disconnect() {{}} }}; }}
  createStereoPanner() {{ return {{ pan: makeParam(0), connect() {{}}, disconnect() {{}} }}; }}
  createChannelSplitter() {{ return {{ connect() {{}}, disconnect() {{}} }}; }}
  createChannelMerger() {{ return {{ connect() {{}}, disconnect() {{}} }}; }}
  createScriptProcessor() {{ return {{ onaudioprocess: null, connect() {{}}, disconnect() {{}} }}; }}
  createOscillator() {{ return {{ type: 'sine', frequency: makeParam(440), connect() {{}}, disconnect() {{}}, start() {{}}, stop() {{}} }}; }}
  createBuffer(ch, len, sr) {{
    if (!Number.isFinite(sr) || sr < 8000 || sr > 384000) {{
      throw new RangeError('Invalid sampleRate: ' + sr);
    }}
    if (!Number.isFinite(len) || len <= 0) {{
      throw new RangeError('Invalid length: ' + len);
    }}
    const data = Array.from({{ length: ch }}, () => new Float32Array(len));
    return {{
      numberOfChannels: ch,
      length: len,
      sampleRate: sr,
      duration: len / sr,
      getChannelData: (i) => data[i],
    }};
  }}
  createBufferSource() {{
    const src = {{
      buffer: null,
      loop: false,
      playbackRate: makeParam(1),
      started: false,
      stopped: false,
      connectedTo: null,
      connect(dst) {{ this.connectedTo = dst; }},
      disconnect() {{ this.connectedTo = null; }},
      start() {{ this.started = true; startedBufferSources.push(this); }},
      stop() {{ this.stopped = true; }},
    }};
    return src;
  }}
  resume() {{ return Promise.resolve(); }}
  close() {{ return Promise.resolve(); }}
}}

let idbStored = null;
let idbAbortNextWrite = false;
const mockIndexedDB = {{
  open() {{
    const req = {{ result: null, onupgradeneeded: null, onsuccess: null, onerror: null }};
    Promise.resolve().then(() => {{
      const db = {{
        objectStoreNames: {{ contains: () => true }},
        createObjectStore() {{}},
        transaction(storeName, mode) {{
          const tx = {{
            oncomplete: null,
            onerror: null,
            onabort: null,
            objectStore() {{
              return {{
                put(val) {{
                  const putReq = {{ onsuccess: null, onerror: null }};
                  Promise.resolve().then(() => {{
                    if (idbAbortNextWrite) {{
                      idbAbortNextWrite = false;
                      if (tx.onabort) tx.onabort({{ target: {{ error: new Error('QuotaExceededError') }} }});
                    }} else {{
                      idbStored = val;
                      if (tx.oncomplete) tx.oncomplete();
                    }}
                  }});
                  return putReq;
                }},
                get() {{
                  const getReq = {{ result: idbStored, onsuccess: null, onerror: null }};
                  Promise.resolve().then(() => {{
                    if (getReq.onsuccess) getReq.onsuccess();
                  }});
                  return getReq;
                }},
                delete() {{
                  Promise.resolve().then(() => {{
                    idbStored = null;
                    if (tx.oncomplete) tx.oncomplete();
                  }});
                }},
              }};
            }},
          }};
          return tx;
        }},
      }};
      req.result = db;
      if (req.onsuccess) req.onsuccess();
    }});
    return req;
  }},
}};

const sandbox = {{
  console, Math, JSON, Number, String, Boolean, Array, Object, Map, Set, Promise,
  Float32Array, Float64Array, Int16Array, Uint8Array, DataView, ArrayBuffer, RegExp, Date, Error, RangeError,
  performance: {{ now: () => mockTime * 1000 }},
  AudioContext: MockAudioContext,
  indexedDB: mockIndexedDB,
  startedBufferSources,
  gainNodes,
  setIdbStored: (v) => {{ idbStored = v; }},
  setIdbAbortNextWrite: (v) => {{ idbAbortNextWrite = !!v; }},
  advanceTime: (sec) => {{ mockTime += sec; }},
  setTimeout: (fn) => 1,
  realSetTimeout: setTimeout,
  clearTimeout: () => {{}},
  setInterval: () => 1,
  clearInterval: () => {{}},
  HX: {{ S: {{ session: {{ tempo: 120 }} }}, on: () => () => {{}}, emit() {{}} }},
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(LOOPER_AUDIO_JS))}, 'utf8'), ctx, {{ filename: 'looper_audio.js' }});

Promise.resolve().then(() => vm.runInContext(`(async () => {{
{body}
}})()`, ctx)).then((res) => {{
  process.stdout.write(JSON.stringify(res));
}}).catch((err) => {{
  process.stderr.write(String(err && err.stack || err));
  process.exit(1);
}});
"""
        return _run_node(script)

    def test_undo_cleared_muted_slot_and_unmute_plays_audio(self):
        res = self._run_looper_audio("""
const la = window.HX.looperAudio;
la.getAudioContext();
la.setTimingMode('grid');
la.setBars(1, 0);
la.tap(0); // start recording
advanceTime(2.0);
la.tap(0); // finalize -> playing

// Mute slot 0, then clear it, then undo the clear
la.setMuted(0, true);
const stateMuted = la.getState().slots[0].state;
la.clear(0);
const sourcesBeforeUndo = startedBufferSources.length;
la.undo(0);
const stateAfterUndo = la.getState().slots[0].state;
const sourcesAfterUndo = startedBufferSources.length;

// Now unmute slot 0 -> must have an active, non-stopped BufferSourceNode with audible gain!
la.setMuted(0, false);
const stateAfterUnmute = la.getState().slots[0].state;
const activeSources = startedBufferSources.filter((s) => s.started && !s.stopped);
const activeGain = activeSources.length && activeSources[activeSources.length - 1].connectedTo
  ? activeSources[activeSources.length - 1].connectedTo.gain.value
  : 0;

return {
  stateMuted,
  stateAfterUndo,
  stateAfterUnmute,
  sourcesStartedOnUndoOrUnmute: startedBufferSources.length - sourcesBeforeUndo,
  activeSourceCount: activeSources.length,
  activeGain,
};
""")
        self.assertEqual(res["stateMuted"], "muted")
        self.assertEqual(res["stateAfterUndo"], "muted")
        self.assertEqual(res["stateAfterUnmute"], "playing")
        self.assertGreaterEqual(res["activeSourceCount"], 1, "Unmuting undone muted slot must have a live BufferSourceNode")
        self.assertGreater(res["activeGain"], 0.1, "Unmuted slot must have audible gain")

    def test_restore_autosave_sanitizes_corrupted_nan_and_negative_samplerate(self):
        res = self._run_looper_audio("""
const la = window.HX.looperAudio;
la.getAudioContext();
// Let the boot-time non-blocking restoreAutosave() settle on empty IDB first
await new Promise((r) => realSetTimeout(r, 15));
const badL = new Float32Array(64);
badL[0] = NaN;
badL[1] = Infinity;
badL[2] = -Infinity;
badL[3] = 0.42;
const badR = new Float32Array(32); // shorter than badL AND shorter than declared lengthSamples
badR[0] = NaN;
badR[3] = -0.25;

setIdbStored({
  version: 1,
  savedAt: Date.now(),
  slotCount: 8,
  slots: [
    {
      slot: 0,
      has_audio: true,
      lengthSamples: 999999,
      sampleRate: -48000,
      pcmL: badL,
      pcmR: badR,
      peaks: new Array(64).fill(NaN),
    },
    {
      slot: 1,
      has_audio: true,
      lengthSamples: 100,
      sampleRate: 0,
      pcmL: 'not-a-typed-array',
      pcmR: null,
    },
  ],
});

const restored = await la.restoreAutosave();
const st = la.getState();
// Start playback on slot 0 to inspect created AudioBuffer and reverse AudioBuffer
la.tap(0);
const fwdBuf = startedBufferSources[startedBufferSources.length - 1].buffer;
const fwdL = Array.from(fwdBuf.getChannelData(0));
const fwdR = Array.from(fwdBuf.getChannelData(1));
la.setReverse(0, true);
const revBuf = startedBufferSources[startedBufferSources.length - 1].buffer;
const revL = Array.from(revBuf.getChannelData(0));
const revR = Array.from(revBuf.getChannelData(1));

return {
  restored,
  slot0HasAudio: st.slots[0].has_audio,
  slot0Len: fwdBuf.length,
  slot0Sr: fwdBuf.sampleRate,
  slot1HasAudio: st.slots[1].has_audio,
  fwdFinite: fwdL.every(Number.isFinite) && fwdR.every(Number.isFinite),
  revFinite: revL.every(Number.isFinite) && revR.every(Number.isFinite),
  fwdL0: fwdL[0],
  fwdL3: fwdL[3],
  revLLastMinus3: revL[revL.length - 1 - 3],
  peaksFinite: la.getSlotPeaks(0).every(Number.isFinite),
};
""")
        self.assertTrue(res["restored"])
        self.assertTrue(res["slot0HasAudio"])
        self.assertEqual(res["slot0Len"], 32)
        self.assertEqual(res["slot0Sr"], 48000)
        self.assertFalse(res["slot1HasAudio"])
        self.assertTrue(res["fwdFinite"])
        self.assertTrue(res["revFinite"])
        self.assertEqual(res["fwdL0"], 0)
        self.assertAlmostEqual(res["fwdL3"], 0.42, places=4)
        self.assertAlmostEqual(res["revLLastMinus3"], 0.42, places=4)
        self.assertTrue(res["peaksFinite"])

    def test_clear_all_does_not_double_push_slot_undo_stack(self):
        res = self._run_looper_audio("""
const la = window.HX.looperAudio;
la.getAudioContext();
la.setTimingMode('grid');
la.setBars(1, 0);
la.tap(0); // rec layer 1
advanceTime(2.0);
la.tap(0); // finalize layer 1 (layers === 1)
la.tap(0); // overdub layer 2
advanceTime(0.5);
la.tap(0); // stop overdub (layers === 2, undoStack has layer 1)
const layersBeforeClearAll = la.getState().slots[0].layers;

la.clearAll();
const layersAfterClearAll = la.getState().slots[0].layers;

la.undo(); // 1st undo restores clearAll (layers === 2)
const layersAfterUndo1 = la.getState().slots[0].layers;

la.undo(); // 2nd undo MUST restore layer 1 immediately (no duplicate clear snapshot!)
const layersAfterUndo2 = la.getState().slots[0].layers;

return {
  layersBeforeClearAll,
  layersAfterClearAll,
  layersAfterUndo1,
  layersAfterUndo2,
};
""")
        self.assertEqual(res["layersBeforeClearAll"], 2)
        self.assertEqual(res["layersAfterClearAll"], 0)
        self.assertEqual(res["layersAfterUndo1"], 2)
        self.assertEqual(res["layersAfterUndo2"], 1)

    def test_write_autosave_now_settles_on_tx_onabort(self):
        res = self._run_looper_audio("""
const la = window.HX.looperAudio;
setIdbAbortNextWrite(true);
const result = await Promise.race([
  la.writeAutosaveNow(),
  new Promise((resolve) => realSetTimeout(() => resolve('HUNG'), 150)),
]);
return { result };
""")
        self.assertIs(res["result"], False, "writeAutosaveNow() must settle to false on tx.onabort")

    def test_looper_worklet_mid_block_flush_mismatched_channels_and_non_finite_samples(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');

const posted = [];
let Registered = null;
const sandbox = {{
  Float32Array, Math, Number, Array, Object,
  currentFrame: 1000,
  AudioWorkletProcessor: class {{
    constructor() {{
      this.port = {{
        onmessage: null,
        postMessage(msg) {{ posted.push(msg); }},
      }};
    }}
  }},
  registerProcessor(name, cls) {{ Registered = cls; }},
}};
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(LOOPER_WORKLET_JS))}, 'utf8'), ctx, {{ filename: 'looper_worklet.js' }});

const proc = new Registered();
proc.port.onmessage({{ data: {{ type: 'active', value: true }} }});

// Feed 100 + 100 + 128 + 200 samples -> mid-block flush at i=55 in block 3 (frame 1200 + 55 + 1 = 1256!)
sandbox.currentFrame = 1000;
proc.process([[new Float32Array(100).fill(0.25), new Float32Array(100).fill(0.25)]]);
sandbox.currentFrame = 1100;
proc.process([[new Float32Array(100).fill(0.25), new Float32Array(100).fill(0.25)]]);
sandbox.currentFrame = 1200;
proc.process([[new Float32Array(128).fill(0.5), new Float32Array(128).fill(0.5)]]);
sandbox.currentFrame = 1328;
proc.process([[new Float32Array(200).fill(0.5), new Float32Array(200).fill(0.5)]]);

const chunk1Start = posted[0] ? posted[0].startFrame : null;
const chunk1N = posted[0] ? posted[0].n : null;
const chunk2Start = posted[1] ? posted[1].startFrame : null;
const chunk2N = posted[1] ? posted[1].n : null;

// Flush remainder, then test mismatched L/R lengths + NaN / Infinity sanitization
proc.port.onmessage({{ data: {{ type: 'flush' }} }});
posted.length = 0;

const inL = new Float32Array(128).fill(0.5);
inL[0] = NaN;
inL[1] = Infinity;
inL[2] = -Infinity;
const inR = new Float32Array(64).fill(-0.4);
inR[0] = NaN;
inR[1] = Infinity;
sandbox.currentFrame = 2000;
proc.process([[inL, inR]]);
proc.port.onmessage({{ data: {{ type: 'flush' }} }});

const msg = posted[0];
const lArr = Array.from(msg.l);
const rArr = Array.from(msg.r);
const allFinite = lArr.every(Number.isFinite) && rArr.every(Number.isFinite);
const trailingRZero = rArr.slice(64).every((v) => v === 0);

process.stdout.write(JSON.stringify({{
  chunk1Start,
  chunk1N,
  chunk2Start,
  chunk2N,
  n: msg.n,
  allFinite,
  trailingRZero,
  peakL: msg.peakL,
  peakR: msg.peakR,
  l0: lArr[0],
  r0: rArr[0],
}}));
"""
        res = _run_node(script)
        self.assertEqual(res["chunk1Start"], 1000)
        self.assertEqual(res["chunk1N"], 256)
        self.assertEqual(res["chunk2Start"], 1256, "Mid-block flush must set next chunk startFrame to currentFrame + i + 1")
        self.assertEqual(res["chunk2N"], 256)
        self.assertEqual(res["n"], 128)
        self.assertTrue(res["allFinite"])
        self.assertTrue(res["trailingRZero"])
        self.assertAlmostEqual(res["peakL"], 0.5, places=4)
        self.assertAlmostEqual(res["peakR"], 0.4, places=4)
        self.assertEqual(res["l0"], 0)
        self.assertEqual(res["r0"], 0)

    def test_looper_view_keydown_respects_default_prevented_and_stops_propagation(self):
        script = f"""
const fs = require('fs');
const vm = require('vm');

function makeClassList() {{
  const s = new Set();
  return {{
    add(...xs) {{ xs.forEach((x) => x && s.add(x)); }},
    remove(...xs) {{ xs.forEach((x) => s.delete(x)); }},
    toggle(x, f) {{ const on = f !== undefined ? !!f : !s.has(x); if (on) s.add(x); else s.delete(x); return on; }},
    contains(x) {{ return s.has(x); }},
  }};
}}
function makeEl(tag) {{
  const attrs = {{}};
  const listeners = {{}};
  const el = {{
    nodeType: 1,
    tagName: String(tag || 'DIV').toUpperCase(),
    children: [],
    childNodes: [],
    parentNode: null,
    textContent: '',
    value: '',
    hidden: false,
    disabled: false,
    dataset: {{}},
    classList: makeClassList(),
    style: new Proxy({{}}, {{ get: (t, k) => k === 'setProperty' ? () => {{}} : (t[k] || ''), set: (t, k, v) => {{ t[k] = v; return true; }} }}),
    append(...kids) {{ kids.flat().forEach((k) => {{ if (k && typeof k === 'object') {{ k.parentNode = el; el.children.push(k); }} }}); }},
    appendChild(k) {{ if (k && typeof k === 'object') {{ k.parentNode = el; el.children.push(k); }} return k; }},
    replaceChildren(...kids) {{ el.children = []; el.append(...kids); }},
    setAttribute(k, v) {{ attrs[k] = String(v); }},
    getAttribute(k) {{ return k in attrs ? attrs[k] : null; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{ if (listeners[ev]) listeners[ev] = listeners[ev].filter((f) => f !== fn); }},
    querySelectorAll() {{ return []; }},
    querySelector() {{ return null; }},
    getContext() {{ return new Proxy({{}}, {{ get: () => () => {{}} }}); }},
  }};
  return el;
}}

const winListeners = {{}};
const taps = [];
const emptySlot = (i) => ({{
  slot: i, name: 'LOOP ' + (i + 1), state: 'empty', bars: 4, multiplier: 1, phase: 0,
  level: 0.85, muted: false, solo: false, speed: 1, reverse: false, has_audio: false,
  layers: 0, assigned_source: 'follow', source_badge: '', peaks: new Array(64).fill(0),
  fx: {{}}, fx_bypass: false,
}});
const looperState = {{
  timing_mode: 'grid', tempo: 120, default_bars: 4, slot_offset: 0, slot_count: 8,
  selected_slot: 0, global_input: 'drums', active_source_label: 'DRUMS',
  metronome: false, monitor: false, quantize: 'Off', cycle_order: 'rec_play_overdub',
  input_status: 'idle', master_fx: {{}}, master_fx_bypass: false, arrange_rec: {{ enabled: false, active: false }},
  slots: Array.from({{ length: 8 }}, (_, i) => emptySlot(i)),
}};

const sandbox = {{
  console, Math, JSON, Number, String, Boolean, Array, Object, Map, Set, Promise, RegExp, Date,
  document: {{
    body: makeEl('body'),
    createElement: makeEl,
    createTextNode: (t) => ({{ nodeType: 3, textContent: String(t) }}),
    getElementById: () => null,
    addEventListener() {{}},
    removeEventListener() {{}},
  }},
  navigator: {{}},
  fetch: () => Promise.resolve({{ ok: false, json: () => Promise.resolve({{}}) }}),
  requestAnimationFrame: () => 1,
  cancelAnimationFrame: () => {{}},
  setInterval: () => 1,
  clearInterval: () => {{}},
  setTimeout: () => 1,
  realSetTimeout: setTimeout,
  clearTimeout: () => {{}},
  addEventListener: (ev, fn) => {{ (winListeners[ev] = winListeners[ev] || []).push(fn); }},
  removeEventListener: (ev, fn) => {{ if (winListeners[ev]) winListeners[ev] = winListeners[ev].filter((f) => f !== fn); }},
  HX: {{
    S: {{ ui: {{ view: 'looper' }}, session: {{ tempo: 120 }} }},
    on: () => () => {{}},
    emit() {{}},
    looperAudio: {{
      SLOT_COUNT: 8,
      DRUM_KIT_PADS: [],
      TRACK_FX_SPECS: [],
      MASTER_FX_SPECS: [],
      getState: () => looperState,
      getSlotPhase: () => 0,
      getInputLevels: () => ({{ peakL: 0, peakR: 0 }}),
      listAudioInputs: () => Promise.resolve([]),
      on: () => () => {{}},
      tap(i) {{ taps.push(i); return {{ slot: i, state: 'recording' }}; }},
      doubleTap(i) {{ taps.push('dbl:' + i); return {{ slot: i, state: 'stopped' }}; }},
    }},
  }},
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(LOOPER_VIEW_JS))}, 'utf8'), ctx, {{ filename: 'looper_view.js' }});

const host = makeEl('div');
sandbox.HX.looperView.mount(host);

let prevented1 = false, stopped1 = false;
const ev1 = {{
  type: 'keydown', code: 'Digit1', key: '1', defaultPrevented: true, target: sandbox.document.body,
  preventDefault() {{ prevented1 = true; }},
  stopPropagation() {{ stopped1 = true; }},
}};
(winListeners.keydown || []).forEach((fn) => fn(ev1));
const tapsAfterPrevented = taps.slice();

let prevented2 = false, stopped2 = false;
const ev2 = {{
  type: 'keydown', code: 'Digit3', key: '3', defaultPrevented: false, target: sandbox.document.body,
  preventDefault() {{ prevented2 = true; this.defaultPrevented = true; }},
  stopPropagation() {{ stopped2 = true; }},
}};
(winListeners.keydown || []).forEach((fn) => fn(ev2));
const tapsAfterNormal = taps.slice();

sandbox.HX.looperView.unmount();

process.stdout.write(JSON.stringify({{
  tapsAfterPrevented,
  tapsAfterNormal,
  prevented2,
  stopped2,
}}));
"""
        res = _run_node(script)
        self.assertEqual(res["tapsAfterPrevented"], [])
        self.assertEqual(res["tapsAfterNormal"], [2])
        self.assertTrue(res["prevented2"])
        self.assertTrue(res["stopped2"])


@unittest.skipUnless(NODE, "Node.js required for JS runtime tests")
class TestControllerCompanionAndPushBridgeFixes(unittest.TestCase):
    def _run_companion(self, body: str, throw_quota: bool = False) -> dict:
        script = f"""
const fs = require('fs');
const vm = require('vm');

function makeClassList() {{
  const s = new Set();
  return {{
    add(...xs) {{ xs.forEach((x) => x && s.add(x)); }},
    remove(...xs) {{ xs.forEach((x) => s.delete(x)); }},
    toggle(x, f) {{ if (f === undefined) {{ if (s.has(x)) s.delete(x); else s.add(x); }} else if (f) s.add(x); else s.delete(x); }},
    contains(x) {{ return s.has(x); }},
    toString() {{ return Array.from(s).join(' '); }},
  }};
}}

function makeEl(tag) {{
  const attrs = {{}};
  const listeners = {{}};
  const styleMap = {{}};
  const node = {{
    tagName: String(tag || 'div').toUpperCase(),
    nodeType: 1,
    children: [],
    parentNode: null,
    style: new Proxy(styleMap, {{
      get(t, k) {{
        if (k === 'setProperty') return (pk, pv) => {{ t[pk] = String(pv); }};
        return t[k] || '';
      }},
      set(t, k, v) {{ t[k] = String(v); return true; }},
    }}),
    dataset: {{}},
    classList: makeClassList(),
    textContent: '',
    value: '',
    hidden: false,
    disabled: false,
    width: 960,
    height: 160,
    setAttribute(k, v) {{ attrs[k] = String(v); if (k === 'class') String(v).split(/\\s+/).filter(Boolean).forEach((c) => this.classList.add(c)); }},
    getAttribute(k) {{ return k in attrs ? attrs[k] : null; }},
    removeAttribute(k) {{ delete attrs[k]; }},
    addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    removeEventListener(ev, fn) {{ if (listeners[ev]) listeners[ev] = listeners[ev].filter((x) => x !== fn); }},
    dispatchEvent(e) {{ (listeners[e.type] || []).slice().forEach((fn) => fn(e)); }},
    click() {{ this.dispatchEvent({{ type: 'click', preventDefault() {{}}, stopPropagation() {{}} }}); }},
    append(...kids) {{ kids.forEach((k) => this.appendChild(k)); }},
    appendChild(k) {{
      if (!k) return k;
      if (typeof k === 'string') {{ this.textContent += k; return k; }}
      if (k.parentNode && k.parentNode.removeChild) k.parentNode.removeChild(k);
      k.parentNode = this;
      this.children.push(k);
      return k;
    }},
    removeChild(k) {{
      const i = this.children.indexOf(k);
      if (i >= 0) this.children.splice(i, 1);
      if (k) k.parentNode = null;
      return k;
    }},
    replaceChildren(...kids) {{ this.children = []; this.append(...kids); }},
    contains(other) {{
      let p = other;
      while (p) {{ if (p === this) return true; p = p.parentNode; }}
      return false;
    }},
    querySelectorAll(sel) {{
      const parts = sel.split(',').map((s) => s.trim()).filter(Boolean);
      const out = [];
      const matches = (el, p) => {{
        if (p.startsWith('.')) return el.classList.contains(p.slice(1));
        const m = p.match(/^\\[([^=\\]]+)(?:=["']?([^"'\\]]+)["']?)?\\]$/);
        if (m) return m[2] !== undefined ? el.getAttribute(m[1]) === m[2] : el.getAttribute(m[1]) !== null;
        return el.tagName.toLowerCase() === p.toLowerCase();
      }};
      const walk = (el) => {{
        for (const ch of el.children) {{
          if (parts.some((p) => matches(ch, p))) out.push(ch);
          walk(ch);
        }}
      }};
      walk(this);
      return out;
    }},
    querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: 100, height: 40, right: 100, bottom: 40 }}; }},
    getContext() {{ return new Proxy({{}}, {{ get: () => () => {{}} }}); }},
    focus() {{}},
    blur() {{}},
    get firstChild() {{ return this.children[0] || null; }},
    set className(v) {{ String(v || '').split(/\\s+/).filter(Boolean).forEach((c) => this.classList.add(c)); }},
    get className() {{ return this.classList.toString(); }},
  }};
  return node;
}}

const store = {{}};
const throwQuota = {json.dumps(throw_quota)};
const body = makeEl('body');
const docListeners = {{}};
const document = {{
  body,
  hidden: false,
  createElement: makeEl,
  createElementNS: (_, t) => makeEl(t),
  createTextNode: (t) => ({{ nodeType: 3, textContent: String(t) }}),
  getElementById: () => null,
  querySelector: (s) => body.querySelector(s),
  querySelectorAll: (s) => body.querySelectorAll(s),
  addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
  removeEventListener: (ev, fn) => {{ if (docListeners[ev]) docListeners[ev] = docListeners[ev].filter((x) => x !== fn); }},
}};

const viewHistory = [];
const hostEl = makeEl('div');
body.appendChild(hostEl);

const push3State = {{
  hardwareConnected: false,
  hardwareModel: '',
  measuredFps: 0,
  mode: 'looper',
  layout: 'looper_drums',
  controllers: [],
}};

const sandbox = {{
  window: null,
  document,
  hostEl,
  viewHistory,
  push3State,
  docListeners,
  makeEl,
  localStorage: {{
    getItem: (k) => (k in store ? store[k] : null),
    setItem: (k, v) => {{
      if (throwQuota) throw new Error('QuotaExceededError');
      store[k] = String(v);
    }},
    removeItem: (k) => {{ delete store[k]; }},
  }},
  navigator: {{}},
  fetch: () => Promise.resolve({{ ok: false, json: () => Promise.resolve({{}}) }}),
  EventSource: undefined,
  requestAnimationFrame: () => 0,
  cancelAnimationFrame: () => {{}},
  setInterval: () => 1,
  clearInterval: () => {{}},
  setTimeout: () => 1,
  realSetTimeout: setTimeout,
  clearTimeout: () => {{}},
  addEventListener: () => {{}},
  removeEventListener: () => {{}},
  performance: {{ now: () => 0 }},
  Math, Number, String, Array, Object, Date, Set, Map, RegExp, JSON, Promise, console, Error,
  HX: {{
    S: {{ ui: {{ view: 'mixer' }}, session: {{ tempo: 120 }} }},
    on: () => () => {{}},
    emit() {{}},
    setView(v) {{
      viewHistory.push(v);
      const prev = sandbox.HX.S.ui.view;
      if (prev === 'controller' && v !== 'controller' && sandbox.HX.controllerCompanion) {{
        sandbox.HX.controllerCompanion.unmount();
      }}
      if (v === 'controller' && sandbox.HX.controllerCompanion) {{
        sandbox.HX.controllerCompanion.mount(hostEl);
      }}
      sandbox.HX.S.ui.view = v;
    }},
    push3: {{
      getState: () => push3State,
      isOpen: () => false,
      isStreaming: () => false,
    }},
  }},
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
vm.runInNewContext(fs.readFileSync({json.dumps(str(CONTROLLER_COMPANION_JS))}, 'utf8'), sandbox);

const res = vm.runInNewContext(`(() => {{
function dispatchDocEscape(opts) {{
  let prevented = false, stopped = false, stoppedImm = false;
  const ev = Object.assign({{
    type: 'keydown',
    key: 'Escape',
    target: document.body,
    defaultPrevented: false,
    preventDefault() {{ prevented = true; this.defaultPrevented = true; }},
    stopPropagation() {{ stopped = true; }},
    stopImmediatePropagation() {{ stoppedImm = true; }},
  }}, opts || {{}});
  for (const fn of (docListeners.keydown || []).slice()) {{
    fn(ev);
    if (stoppedImm) break;
  }}
  return {{ prevented, stopped, stoppedImm }};
}}
{body}
}})()`, sandbox);
process.stdout.write(JSON.stringify(res));
"""
        return _run_node(script)

    def test_pad_matrix_buttons_all_have_accessible_names(self):
        res = self._run_companion("""
const cc = window.HX.controllerCompanion;
cc.mount(hostEl, 'push3');
// Force an led_grid with empty labels to prove fallback aria-label persists
const emptyGrid = Array.from({ length: 8 }, () => Array.from({ length: 8 }, () => ({ rgb: [10, 20, 30], label: '' })));
cc.syncStatus({ mode: 'pedalboard', layout: 'pedalboard', led_grid: emptyGrid });
const pads = hostEl.querySelectorAll('.cc-pad');
const missingAria = pads.filter((p) => {
  const lbl = p.getAttribute('aria-label');
  return !lbl || !lbl.trim();
}).length;
const sampleLabels = pads.slice(0, 4).map((p) => p.getAttribute('aria-label'));
return { padCount: pads.length, missingAria, sampleLabels };
""")
        self.assertEqual(res["padCount"], 64)
        self.assertEqual(res["missingAria"], 0, "Every 8x8 .cc-pad button must have a non-empty aria-label")

    def test_companion_closes_on_escape_and_tour_escape_stops_propagation(self):
        res = self._run_companion("""
const cc = window.HX.controllerCompanion;
push3State.hardwareConnected = true;
push3State.hardwareModel = 'Push 3';
// Start in 'mixer' view, open Companion in 'looper' mode
window.HX.S.ui.view = 'mixer';
cc.open('push3', 'looper');
cc.syncStatus({ display: { connected: true, model: 'Push 3' }, midi: { connected: true } });

// Ensure tour is open
const tourOpenBefore = cc.getLooperTourState().open;
// Escape #1: closes tour ONLY, stops propagation, Companion stays open!
const esc1 = dispatchDocEscape();
const tourOpenAfterEsc1 = cc.getLooperTourState().open;
const viewAfterEsc1 = window.HX.S.ui.view;

// Escape #2 inside an <input>: must NOT close Companion
const inp = makeEl('input');
dispatchDocEscape({ target: inp });
const viewAfterInputEsc = window.HX.S.ui.view;

// Escape #3 with layout popover open: closes popover ONLY, Companion stays open
cc.openLayoutMenu();
dispatchDocEscape();
const viewAfterLayoutEsc = window.HX.S.ui.view;

// Escape #4 with no popover/tour/input: closes Companion back to previous view ('mixer')!
const esc4 = dispatchDocEscape();
const viewAfterEsc4 = window.HX.S.ui.view;
const mountedAfterEsc4 = cc.isMounted();

return {
  tourOpenBefore,
  esc1,
  tourOpenAfterEsc1,
  viewAfterEsc1,
  viewAfterInputEsc,
  viewAfterLayoutEsc,
  esc4,
  viewAfterEsc4,
  mountedAfterEsc4,
};
""")
        self.assertTrue(res["tourOpenBefore"])
        self.assertTrue(res["esc1"]["stopped"], "Closing Looper Pad Tour on Escape must call stopPropagation()")
        self.assertFalse(res["tourOpenAfterEsc1"])
        self.assertEqual(res["viewAfterEsc1"], "controller")
        self.assertEqual(res["viewAfterInputEsc"], "controller")
        self.assertEqual(res["viewAfterLayoutEsc"], "controller")
        self.assertEqual(res["viewAfterEsc4"], "mixer", "Escape in Companion must close back to previous view")
        self.assertFalse(res["mountedAfterEsc4"])

    def test_looper_tour_quota_exceeded_no_infinite_loop_and_disconnect_closes(self):
        res = self._run_companion("""
const cc = window.HX.controllerCompanion;
push3State.hardwareConnected = true;
push3State.hardwareModel = 'Push 3';
cc.syncStatus({ display: { connected: true, model: 'Push 3' }, midi: { connected: true } });

// First prompt opens despite QuotaExceededError on localStorage
const p1 = cc.maybePromptLooperTour();
const open1 = cc.getLooperTourState().open;
cc.closeLooperTour(true); // triggers markLooperTourSeen -> localStorage.setItem throws QuotaExceededError!

// Re-prompting / refreshing must NOT reopen the tour!
const p2 = cc.maybePromptLooperTour();
cc.refresh();
const open2 = cc.getLooperTourState().open;

// Now connect a different pad controller, open its tour, then disconnect and refresh() -> tour must close!
push3State.hardwareConnected = false;
push3State.hardwareModel = '';
cc.syncStatus({
  display: { connected: false, model: '' },
  midi: { connected: false },
  controllers: [{ name: 'Pad Matrix 16', connected: true, hasPads: true, kind: 'external' }],
});
const p3 = cc.maybePromptLooperTour();
const openBeforeDisc = cc.getLooperTourState().open;

// Disconnect controller & push3 bridge, then refresh()
push3State.controllers = [];
cc.syncStatus({ display: { connected: false, model: '' }, midi: { connected: false }, controllers: [] });
cc.refresh();
const openAfterDisc1 = cc.getLooperTourState().open;

// Also test Push 3 connected -> force prompt open -> bridge hardwareConnected transitions to false during refresh()
push3State.hardwareConnected = true;
push3State.hardwareModel = 'Push 3';
cc.refresh();
cc.maybePromptLooperTour(true);
const openPushBeforeDisc = cc.getLooperTourState().open;
push3State.hardwareConnected = false;
push3State.hardwareModel = '';
cc.refresh();
const openPushAfterDisc = cc.getLooperTourState().open;

return {
  p1, open1, p2, open2, p3,
  openBeforeDisc, openAfterDisc1,
  openPushBeforeDisc, openPushAfterDisc,
};
""", throw_quota=True)
        self.assertTrue(res["p1"])
        self.assertTrue(res["open1"])
        self.assertFalse(res["p2"], "In-memory seen Set must prevent infinite popup loop on QuotaExceededError")
        self.assertFalse(res["open2"])
        self.assertTrue(res["p3"])
        self.assertTrue(res["openBeforeDisc"])
        self.assertFalse(res["openAfterDisc1"], "Tour must close when pad controller disconnects")
        self.assertTrue(res["openPushBeforeDisc"])
        self.assertFalse(res["openPushAfterDisc"], "Tour must close when hardwareConnected transitions to false during refresh()")

    def _run_push_bridge(self, body: str) -> dict:
        script = f"""
const fs = require('fs');
const vm = require('vm');

const winListeners = {{}};
const emitted = [];
let fetchHandler = () => Promise.resolve({{ ok: true, json: () => Promise.resolve({{ ok: true }}) }});

const sandbox = {{
  console, Math, JSON, Number, String, Boolean, Array, Object, Map, Set, Promise, RegExp, Date, Error,
  Uint8Array, Float32Array,
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
  performance: {{ now: () => 0 }},
  setTimeout: () => 1,
  realSetTimeout: setTimeout,
  clearTimeout: () => {{}},
  setInterval: () => 1,
  clearInterval: () => {{}},
  requestAnimationFrame: () => 1,
  cancelAnimationFrame: () => {{}},
  localStorage: {{ getItem: () => null, setItem() {{}}, removeItem() {{}} }},
  addEventListener: (ev, fn) => {{ (winListeners[ev] = winListeners[ev] || []).push(fn); }},
  removeEventListener: (ev, fn) => {{ if (winListeners[ev]) winListeners[ev] = winListeners[ev].filter((x) => x !== fn); }},
  document: {{
    readyState: 'complete',
    hidden: false,
    body: {{ tagName: 'BODY', appendChild() {{}} }},
    getElementById: () => null,
    createElement: () => ({{
      tagName: 'DIV', style: {{}}, classList: {{ add() {{}}, remove() {{}}, toggle() {{}} }},
      setAttribute() {{}}, appendChild() {{}}, addEventListener() {{}},
      getContext: () => new Proxy({{}}, {{ get: () => () => {{}} }}),
    }}),
    addEventListener() {{}},
    removeEventListener() {{}},
  }},
  fetch: (...args) => fetchHandler(...args),
  setFetchHandler: (fn) => {{ fetchHandler = fn; }},
  winListeners,
  emitted,
  HX: {{
    S: {{ ui: {{ view: 'arrange' }}, session: {{ tempo: 120 }} }},
    on: () => () => {{}},
    emit: (ev, data) => {{ emitted.push({{ ev, data }}); }},
    modalOpen: () => false,
  }},
}};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(str(PUSH_BRIDGE_JS))}, 'utf8'), ctx, {{ filename: 'push_bridge.js' }});

Promise.resolve().then(() => vm.runInContext(`(async () => {{
{body}
}})()`, ctx)).then((res) => {{
  process.stdout.write(JSON.stringify(res));
}}).catch((err) => {{
  process.stderr.write(String(err && err.stack || err));
  process.exit(1);
}});
"""
        return _run_node(script)

    def test_push_bridge_set_push_layout_ingests_flat_and_wrapped_responses(self):
        res = self._run_push_bridge("""
const flatGrid = [[{ rgb: [11, 22, 33], label: 'FLAT' }]];
setFetchHandler((url) => Promise.resolve({
  ok: true,
  json: () => Promise.resolve({
    ok: true,
    layout: 'looper_synth',
    looper_sublayout: 'synth',
    event_seq: 77,
    led_grid: flatGrid,
  }),
}));

window.HX.push3.setPushLayout('looper_synth');
await new Promise((r) => realSetTimeout(r, 15));
const flatStatusEvents = emitted.filter((e) => e.ev === 'push3_status');
const stAfterFlat = window.HX.push3.getState();

// Also confirm wrapped { status: { ... } } still works
const wrappedGrid = [[{ rgb: [44, 55, 66], label: 'WRAP' }]];
setFetchHandler((url) => Promise.resolve({
  ok: true,
  json: () => Promise.resolve({
    ok: true,
    status: {
      layout: 'looper_drums',
      looper_sublayout: 'drums',
      event_seq: 88,
      led_grid: wrappedGrid,
    },
  }),
}));
window.HX.push3.setPushLayout('looper_drums');
await new Promise((r) => realSetTimeout(r, 15));
const stAfterWrapped = window.HX.push3.getState();

return {
  flatStatusCount: flatStatusEvents.length,
  flatGridLabel: stAfterFlat.ledGrid && stAfterFlat.ledGrid[0] && stAfterFlat.ledGrid[0][0].label,
  wrappedGridLabel: stAfterWrapped.ledGrid && stAfterWrapped.ledGrid[0] && stAfterWrapped.ledGrid[0][0].label,
};
""")
        self.assertGreaterEqual(res["flatStatusCount"], 1, "Flat /api/daw/push/layout response must be ingested")
        self.assertEqual(res["flatGridLabel"], "FLAT")
        self.assertEqual(res["wrappedGridLabel"], "WRAP")

    def test_push_bridge_shift_escape_guards_modifiers_inputs_modals_and_stops_propagation(self):
        res = self._run_push_bridge("""
let panicCalls = 0;
window.HX.midiPanic = () => { panicCalls += 1; return true; };

function fireWinKey(opts) {
  let prevented = false, stopped = false;
  const ev = Object.assign({
    type: 'keydown',
    key: 'Escape',
    shiftKey: true,
    metaKey: false,
    ctrlKey: false,
    altKey: false,
    defaultPrevented: false,
    target: document.body,
    preventDefault() { prevented = true; this.defaultPrevented = true; },
    stopPropagation() { stopped = true; },
  }, opts || {});
  (winListeners.keydown || []).forEach((fn) => fn(ev));
  return { prevented, stopped };
}

// Modifier guards
fireWinKey({ metaKey: true });
fireWinKey({ ctrlKey: true });
fireWinKey({ altKey: true });
const afterMods = panicCalls;

// Editable target guards
fireWinKey({ target: { tagName: 'INPUT' } });
fireWinKey({ target: { tagName: 'TEXTAREA' } });
fireWinKey({ target: { tagName: 'SELECT' } });
fireWinKey({ target: { tagName: 'DIV', isContentEditable: true } });
const afterInputs = panicCalls;

// Modal open guard
window.HX.modalOpen = () => true;
fireWinKey({});
const afterModal = panicCalls;

// Clean Shift+Escape fires panic AND calls preventDefault + stopPropagation
window.HX.modalOpen = () => false;
const clean = fireWinKey({});
const afterClean = panicCalls;

return { afterMods, afterInputs, afterModal, afterClean, clean };
""")
        self.assertEqual(res["afterMods"], 0, "Meta/Ctrl/Alt + Shift+Escape must not fire panic")
        self.assertEqual(res["afterInputs"], 0, "Shift+Escape inside editable targets must not fire panic")
        self.assertEqual(res["afterModal"], 0, "Shift+Escape while modalOpen() is true must not fire panic")
        self.assertEqual(res["afterClean"], 1)
        self.assertTrue(res["clean"]["prevented"])
        self.assertTrue(res["clean"]["stopped"], "Shift+Escape must call stopPropagation()")


if __name__ == "__main__":
    unittest.main()
